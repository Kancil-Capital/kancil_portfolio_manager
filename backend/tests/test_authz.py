"""
core/authz.py (principal loading, cache, permission dependencies),
GET /api/me, and the WebSocket's research.read check.
"""

from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import db.supabase as db
from core import authz
from core.authz import Principal, require_group_permission, require_permission
from routers import me
from tests.helpers import ALPHA_ID, BETA_ID, SEEDED, auth_header, client_for, make_token, token_for

# A router that exercises the dependencies the way real endpoints will
probe = APIRouter(prefix="/probe")


@probe.get("/users", dependencies=[Depends(require_permission("users.manage"))])
def _users() -> dict:
    return {"ok": True}


@probe.get("/groups/{group_id}")
def _group_read(
    group_id: UUID, p: Principal = Depends(require_group_permission("group.read")),
) -> dict:
    return {"group": str(group_id), "user": str(p.user_id)}


@probe.post("/groups/{group_id}/tickers")
def _group_edit(
    group_id: UUID, p: Principal = Depends(require_group_permission("group.watchlist.edit")),
) -> dict:
    return {"ok": True}


def _me(name: str, **claims):
    return client_for(me.router).get("/api/me", headers=auth_header(token_for(name, **claims)))


# ── GET /api/me, per seeded role ───────────────────────────────────────────────

@pytest.mark.parametrize("name, role, groups", [
    ("admin", "admin", []),
    ("cio", "cio", []),
    ("pm", "member", [("alpha", "pm")]),
    ("analyst", "member", [("alpha", "analyst")]),
    ("analyst2", "member", [("beta", "analyst")]),
    ("viewer", "readonly", []),
])
def test_me_for_each_seeded_role(principals, name, role, groups):
    r = _me(name)
    assert r.status_code == 200
    body = r.json()
    assert body["user_id"] == SEEDED[name]["user_id"]
    assert body["email"] == f"{name}@kancil.test"
    assert body["role"] == role
    assert body["permissions"] == sorted(SEEDED[name]["permissions"])
    assert [(g["slug"], g["role"]) for g in body["groups"]] == groups


def test_me_pm_and_analyst_get_the_same_group_permissions(principals):
    pm, analyst = _me("pm").json(), _me("analyst").json()
    assert pm["groups"][0]["permissions"] == analyst["groups"][0]["permissions"] == [
        "group.read", "group.watchlist.edit"]


def test_me_unknown_user_is_readonly(principals):
    r = client_for(me.router).get("/api/me", headers=auth_header(make_token()))
    assert r.status_code == 200
    assert r.json()["role"] == "readonly"
    assert r.json()["groups"] == []


def test_me_without_token_is_401():
    assert client_for(me.router).get("/api/me").status_code == 401


def test_role_claims_in_the_token_are_ignored(principals):
    r = _me("viewer", app_metadata={"role": "admin"}, user_metadata={"role": "cio"})
    assert r.json()["role"] == "readonly"
    assert "users.manage" not in r.json()["permissions"]


# ── require_permission / require_group_permission ──────────────────────────────

def _probe(method: str, path: str, name: str):
    return client_for(probe).request(method, path, headers=auth_header(token_for(name)))


@pytest.mark.parametrize("name, code", [
    ("admin", 200), ("cio", 200), ("pm", 403), ("analyst", 403), ("viewer", 403),
])
def test_require_permission(principals, name, code):
    r = _probe("GET", "/probe/users", name)
    assert r.status_code == code
    if code == 403:
        assert r.json() == {"detail": "Missing permission: users.manage"}


def test_require_permission_without_token_is_401():
    assert client_for(probe).get("/probe/users").status_code == 401


@pytest.mark.parametrize("name, group, read, edit", [
    ("pm", ALPHA_ID, 200, 200),
    ("analyst", ALPHA_ID, 200, 200),     # same rights as the PM
    ("analyst2", ALPHA_ID, 403, 403),    # Beta analyst can't see Alpha
    ("analyst2", BETA_ID, 200, 200),
    ("pm", BETA_ID, 403, 403),
    ("cio", ALPHA_ID, 200, 403),         # View-as: read every group, write none
    ("admin", ALPHA_ID, 403, 403),
    ("viewer", ALPHA_ID, 403, 403),
])
def test_require_group_permission(principals, name, group, read, edit):
    assert _probe("GET", f"/probe/groups/{group}", name).status_code == read
    r = _probe("POST", f"/probe/groups/{group}/tickers", name)
    assert r.status_code == edit
    if edit == 403:
        assert r.json() == {"detail": "Missing group permission: group.watchlist.edit"}


def test_require_group_permission_rejects_a_malformed_group_id(principals):
    assert _probe("GET", "/probe/groups/not-a-uuid", "pm").status_code == 422


def test_has_group_read_all_implies_only_group_read():
    p = Principal(user_id=uuid4(), email=None, role="cio",
                  permissions=frozenset({"groups.read_all"}), groups=())
    g = uuid4()
    assert p.has_group(g, "group.read")
    assert not p.has_group(g, "group.watchlist.edit")


# ── Cache ──────────────────────────────────────────────────────────────────────

def test_principal_is_cached_per_user(principals):
    _me("pm"), _me("pm"), _me("analyst")
    assert principals["calls"] == [SEEDED["pm"]["user_id"], SEEDED["analyst"]["user_id"]]


def test_invalidate_principal_takes_effect_immediately(principals):
    _me("pm")
    authz.invalidate_principal(SEEDED["pm"]["user_id"])
    _me("pm")
    assert len(principals["calls"]) == 2


def test_cache_expires_after_the_ttl(principals, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(authz.time, "monotonic", lambda: now[0])
    _me("pm")
    now[0] += authz.PRINCIPAL_TTL_SECONDS - 1
    _me("pm")
    assert len(principals["calls"]) == 1
    now[0] += 2
    _me("pm")
    assert len(principals["calls"]) == 2


def test_revocation_applies_after_invalidation(principals, monkeypatch):
    assert _probe("GET", "/probe/users", "admin").status_code == 200
    demoted = {**SEEDED["admin"], "role": "member", "permissions": ["research.read"]}
    monkeypatch.setattr(db, "get_principal", lambda _uid: demoted)
    assert _probe("GET", "/probe/users", "admin").status_code == 200  # still cached
    authz.invalidate_principal(SEEDED["admin"]["user_id"])
    assert _probe("GET", "/probe/users", "admin").status_code == 403


# ── Failing closed ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", [
    RuntimeError("database unreachable"),
    {"user_id": SEEDED["pm"]["user_id"], "role": "superuser", "permissions": [], "groups": []},
    {"user_id": SEEDED["pm"]["user_id"], "role": "member", "permissions": [],
     "groups": [{"id": ALPHA_ID, "slug": "alpha", "name": "Alpha", "role": "owner",
                 "permissions": []}]},
    {"role": "member"},
])
def test_a_failed_or_malformed_lookup_is_503_and_not_cached(monkeypatch, bad):
    calls = []

    def fake(user_id):
        calls.append(user_id)
        if isinstance(bad, Exception):
            raise bad
        return bad

    monkeypatch.setattr(db, "get_principal", fake)
    for _ in range(2):
        r = _me("pm")
        assert r.status_code == 503
        assert r.json() == {"detail": "Could not check your permissions"}
    assert len(calls) == 2


def test_db_get_principal_rejects_an_empty_response(monkeypatch):
    class Rpc:
        data = None

        def execute(self):
            return self

    class Client:
        def rpc(self, name, params):
            assert (name, params) == ("get_principal", {"p_user": "u-1"})
            return Rpc()

    monkeypatch.setattr(db, "get_client", lambda: Client())
    with pytest.raises(ValueError, match="no principal"):
        db.get_principal("u-1")


# ── WebSocket: research.read ───────────────────────────────────────────────────

@pytest.fixture
def ws_client(fake_db) -> TestClient:
    from routers import research
    fake_db.add_ticker("NVDA", sentiment_ready=True)  # nothing to stream: closes after "done"
    return client_for(research.router)


def _ws_events(client: TestClient, token: str) -> list[dict]:
    events = []
    with client.websocket_connect(f"/api/research/NVDA/scrape-stream?token={token}") as ws:
        try:
            while True:
                events.append(ws.receive_json())
        except WebSocketDisconnect:
            pass
    return events


def test_ws_allows_research_read(principals, ws_client):
    assert [e["stage"] for e in _ws_events(ws_client, token_for("viewer"))] == ["done"]


def test_ws_refuses_a_user_without_research_read(monkeypatch, ws_client):
    nobody = {"user_id": SEEDED["viewer"]["user_id"], "role": "readonly",
              "permissions": [], "groups": []}
    monkeypatch.setattr(db, "get_principal", lambda _uid: nobody)
    assert _ws_events(ws_client, token_for("viewer")) == [
        {"stage": "error", "detail": "Missing permission: research.read"}]


def test_ws_reports_an_unavailable_permission_check(monkeypatch, ws_client):
    def broken(_uid):
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(db, "get_principal", broken)
    assert _ws_events(ws_client, token_for("viewer")) == [
        {"stage": "error", "detail": "Could not check your permissions"}]
