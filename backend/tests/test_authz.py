"""
core/authz.py (principal loading, cache, permission dependencies),
GET /api/me, and the WebSocket's research.read check, against local Supabase:
real logins for the seed.sql users, and the real permission matrix.
"""

from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import db.supabase as db
from core import authz
from core.authz import Principal, require_group_permission, require_permission
from core.config import settings
from routers import me
from tests.helpers import (
    ALPHA_ID,
    BETA_ID,
    SEEDED_IDS,
    auth_header,
    client_for,
    login,
    make_token,
    token_for,
)

# What the authz migration grants each role (the matrix itself is also tested by pgTAP)
_ADMIN = ["audit.read", "groups.manage", "research.read", "tickers.create",
          "tickers.manage_any", "users.invite", "users.manage"]
_MEMBER = ["research.read", "tickers.create"]
PERMISSIONS = {
    "admin": _ADMIN,
    "cio": sorted(_ADMIN + ["dashboard.firm", "groups.read_all"]),
    "pm": _MEMBER, "analyst": _MEMBER, "analyst2": _MEMBER,
    "viewer": ["research.read"],
}

# A router that exercises the dependencies the way real endpoints will
probe = APIRouter(prefix="/probe")


@probe.get("/users", dependencies=[Depends(require_permission("users.manage"))])
def _users() -> dict:
    return {"ok": True}


@probe.post("/tickers", dependencies=[Depends(require_permission("tickers.create"))])
def _create_ticker() -> dict:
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


def _me(name: str, token: str | None = None):
    headers = auth_header(token or token_for(name))
    return client_for(me.router).get("/api/me", headers=headers)


# ── GET /api/me, per seeded role ───────────────────────────────────────────────

@pytest.mark.parametrize("name, role, groups", [
    ("admin", "admin", []),
    ("cio", "cio", []),
    ("pm", "member", [("alpha", "pm")]),
    ("analyst", "member", [("alpha", "analyst")]),
    ("analyst2", "member", [("beta", "analyst")]),
    ("viewer", "readonly", []),
])
def test_me_for_each_seeded_role(name, role, groups):
    r = _me(name)
    assert r.status_code == 200
    body = r.json()
    assert body["user_id"] == SEEDED_IDS[name]
    assert body["email"] == f"{name}@kancil.test"
    assert body["role"] == role
    assert body["permissions"] == PERMISSIONS[name]
    assert [(g["slug"], g["role"]) for g in body["groups"]] == groups


def test_me_pm_and_analyst_get_the_same_group_permissions():
    pm, analyst = _me("pm").json(), _me("analyst").json()
    assert pm["groups"][0]["permissions"] == analyst["groups"][0]["permissions"] == [
        "group.read", "group.watchlist.edit"]


def test_me_unknown_user_is_readonly():
    # A valid token for an account with no row in authz: the database's default
    r = client_for(me.router).get("/api/me", headers=auth_header(make_token()))
    assert r.status_code == 200
    assert r.json()["role"] == "readonly"
    assert r.json()["groups"] == []


def test_me_without_token_is_401():
    assert client_for(me.router).get("/api/me").status_code == 401


@pytest.fixture
def viewer_claims_a_role():
    """The viewer sets user_metadata.role = "cio" on their own account, which any
    user can do through Supabase Auth, then logs in again. Undone afterwards."""

    def set_role(value):
        r = httpx.put(f"{settings.supabase_url}/auth/v1/user",
                      headers={"apikey": settings.supabase_secret_key,
                               **auth_header(login("viewer"))},
                      json={"data": {"role": value}}, timeout=10)
        r.raise_for_status()

    set_role("cio")
    yield login("viewer")
    set_role(None)


def test_a_role_the_user_gave_themselves_is_ignored(viewer_claims_a_role):
    import jwt
    claims = jwt.decode(viewer_claims_a_role, options={"verify_signature": False})
    assert claims["user_metadata"]["role"] == "cio"  # the token really carries it
    r = _me("viewer", viewer_claims_a_role)
    assert r.json()["role"] == "readonly"
    assert "users.manage" not in r.json()["permissions"]


# ── require_permission / require_group_permission ──────────────────────────────

def _probe(method: str, path: str, name: str):
    return client_for(probe).request(method, path, headers=auth_header(token_for(name)))


@pytest.mark.parametrize("name, code", [
    ("admin", 200), ("cio", 200), ("pm", 403), ("analyst", 403), ("viewer", 403),
])
def test_require_permission(name, code):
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
def test_require_group_permission(name, group, read, edit):
    assert _probe("GET", f"/probe/groups/{group}", name).status_code == read
    r = _probe("POST", f"/probe/groups/{group}/tickers", name)
    assert r.status_code == edit
    if edit == 403:
        assert r.json() == {"detail": "Missing group permission: group.watchlist.edit"}


def test_require_group_permission_rejects_a_malformed_group_id():
    assert _probe("GET", "/probe/groups/not-a-uuid", "pm").status_code == 422


def test_has_group_read_all_implies_only_group_read():
    p = Principal(user_id=uuid4(), email=None, role="cio",
                  permissions=frozenset({"groups.read_all"}), groups=())
    g = uuid4()
    assert p.has_group(g, "group.read")
    assert not p.has_group(g, "group.watchlist.edit")


# ── Cache ──────────────────────────────────────────────────────────────────────

def test_principal_is_cached_per_user(principal_lookups):
    _me("pm"), _me("pm"), _me("analyst")
    assert principal_lookups == [SEEDED_IDS["pm"], SEEDED_IDS["analyst"]]


def test_invalidate_principal_takes_effect_immediately(principal_lookups):
    _me("pm")
    authz.invalidate_principal(SEEDED_IDS["pm"])
    _me("pm")
    assert len(principal_lookups) == 2


def test_cache_expires_after_the_ttl(principal_lookups, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(authz.time, "monotonic", lambda: now[0])
    _me("pm")
    now[0] += authz.PRINCIPAL_TTL_SECONDS - 1
    _me("pm")
    assert len(principal_lookups) == 1
    now[0] += 2
    _me("pm")
    assert len(principal_lookups) == 2


@pytest.fixture
def analyst_demoted_to_viewer():
    """The admin makes the analyst a Viewer in the database; undone afterwards."""
    def set_role(role):
        db.get_client().rpc("authz_set_role", {
            "p_actor": SEEDED_IDS["admin"], "p_target": SEEDED_IDS["analyst"], "p_role": role,
        }).execute()

    assert _probe("POST", "/probe/tickers", "analyst").status_code == 200  # cached as member
    set_role("readonly")
    yield
    set_role("member")


def test_revocation_applies_after_invalidation(analyst_demoted_to_viewer):
    assert _probe("POST", "/probe/tickers", "analyst").status_code == 200  # still cached
    authz.invalidate_principal(SEEDED_IDS["analyst"])
    r = _probe("POST", "/probe/tickers", "analyst")
    assert r.status_code == 403
    assert r.json() == {"detail": "Missing permission: tickers.create"}


# ── Failing closed ─────────────────────────────────────────────────────────────
# A working database never sends these, so the lookup is replaced to inject them.

@pytest.mark.parametrize("bad", [
    RuntimeError("database unreachable"),
    {"user_id": SEEDED_IDS["pm"], "role": "superuser", "permissions": [], "groups": []},
    {"user_id": SEEDED_IDS["pm"], "role": "member", "permissions": [],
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



# ── WebSocket: research.read ───────────────────────────────────────────────────

@pytest.fixture
def ws_client() -> TestClient:
    # seed.sql's NVDA is already scraped: nothing to stream, so it closes after "done"
    from routers import research
    return client_for(research.router)


def _ws_events(client: TestClient, token: str) -> list[dict]:
    events = []
    with client.websocket_connect("/api/research/NVDA/scrape-stream") as ws:
        ws.send_json({"type": "auth", "token": token})
        try:
            while True:
                events.append(ws.receive_json())
        except WebSocketDisconnect:
            pass
    return events


def test_ws_allows_research_read(ws_client):
    assert [e["stage"] for e in _ws_events(ws_client, token_for("viewer"))] == ["done"]


def test_ws_refuses_a_user_without_research_read(monkeypatch, ws_client):
    # Every seeded role has research.read, so the lookup is replaced for this one
    nobody = {"user_id": SEEDED_IDS["viewer"], "role": "readonly",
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
