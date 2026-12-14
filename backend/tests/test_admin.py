"""
routers/admin.py: the admin console API (issue #8), against local Supabase.

The rules themselves (no self-edits, no granting admin, PMs can't manage
members, everything audited) are enforced and tested in the database
(supabase/tests/02_authz.sql, 05_admin_console.sql). Here: who may call what,
the invite defaults, how database refusals map to HTTP, and cache invalidation.

Every test changes real accounts and teams; restore_accounts puts them back.
"""

import html
import re
import time
import tomllib
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from postgrest.exceptions import APIError

import db.supabase as db
from core.config import settings
from routers import admin, calendar, me, news, research, tickers
from tests.helpers import ALPHA_ID, auth_header, client_for, token_for
from tests.helpers import SEEDED_IDS as UID

RESTORER = UID["admin"]   # undoes each test's changes through the same authz functions


def state():
    """Every account (role, disabled, teams) and every team, comparable."""
    users = sorted(
        (u["user_id"], u["email"], u["role"], u["disabled"],
         tuple(sorted((g["id"], g["role"]) for g in u["groups"])))
        for u in db.list_users())
    groups = sorted((g["id"], g["slug"], g["name"]) for g in db.list_groups())
    return users, groups


@pytest.fixture(autouse=True)
def restore_accounts():
    users = {u["user_id"]: u for u in db.list_users()}
    groups = {g["id"]: g for g in db.list_groups()}
    yield
    auth = db.get_client().auth.admin
    for uid in {u["user_id"] for u in db.list_users()} - users.keys():
        auth.delete_user(uid)                                  # invited by the test
    for g in db.list_groups():
        if g["id"] not in groups:                              # created by the test
            for m in g["members"]:
                db.set_membership(RESTORER, g["id"], m["user_id"], None)
            db.delete_group(RESTORER, g["id"])
        elif g["name"] != groups[g["id"]]["name"]:
            db.rename_group(RESTORER, g["id"], groups[g["id"]]["name"])
    now = {u["user_id"]: u for u in db.list_users()}
    for uid, before in users.items():
        after = now[uid]
        if after["disabled"] != before["disabled"]:
            db.set_banned(uid, before["disabled"])
        if after["role"] != before["role"]:
            db.set_role(RESTORER, uid, before["role"])
        was = {g["id"]: g["role"] for g in before["groups"]}
        is_ = {g["id"]: g["role"] for g in after["groups"]}
        for gid in was.keys() | is_.keys():
            if was.get(gid) != is_.get(gid):
                db.set_membership(RESTORER, gid, uid, was.get(gid))


def _call(method, path, name, **kw):
    return client_for(admin.router).request(method, f"/api/admin{path}",
                                            headers=auth_header(token_for(name)), **kw)


def _me(name: str, token: str | None = None):
    return client_for(me.router).get("/api/me", headers=auth_header(token or token_for(name)))


def _user(email: str) -> dict | None:
    return next((u for u in db.list_users() if u["email"] == email), None)


def _group(slug: str) -> dict | None:
    return next((g for g in db.list_groups() if g["slug"] == slug), None)


# ── Who may call what ──────────────────────────────────────────────────────────

ENDPOINTS = [
    ("GET", "/users", None),
    ("POST", "/users", {"email": "new@kancil.test"}),
    ("PATCH", f"/users/{UID['viewer']}/role", {"role": "member"}),
    ("POST", f"/users/{UID['viewer']}/disable", None),
    ("POST", f"/users/{UID['viewer']}/enable", None),
    ("GET", "/groups", None),
    ("POST", "/groups", {"slug": "gamma", "name": "Gamma"}),
    ("PATCH", f"/groups/{ALPHA_ID}", {"name": "Alpha Fund"}),
    ("DELETE", f"/groups/{ALPHA_ID}", None),
    ("PUT", f"/groups/{ALPHA_ID}/members/{UID['analyst2']}", {"role": "analyst"}),
    ("DELETE", f"/groups/{ALPHA_ID}/members/{UID['analyst']}", None),
    ("GET", "/audit", None),
]


@pytest.mark.parametrize("method, path, body", ENDPOINTS)
@pytest.mark.parametrize("name", ["pm", "analyst", "analyst2", "viewer"])
def test_non_admins_get_403_and_change_nothing(method, path, body, name):
    before = state()
    r = _call(method, path, name, json=body)
    assert r.status_code == 403
    assert r.json()["detail"].startswith("Missing permission:")
    assert state() == before


def test_without_a_token_is_401():
    assert client_for(admin.router).get("/api/admin/users").status_code == 401


# ── Users ──────────────────────────────────────────────────────────────────────

def test_list_users():
    r = _call("GET", "/users", "admin")
    assert r.status_code == 200
    users = {u["email"]: u for u in r.json()}
    assert {f"{n}@kancil.test" for n in UID} <= users.keys()
    analyst = users["analyst@kancil.test"]
    assert (analyst["role"], analyst["disabled"]) == ("member", False)
    assert [(g["slug"], g["role"]) for g in analyst["groups"]] == [("alpha", "analyst")]


def test_invite_defaults_to_analyst():
    r = _call("POST", "/users", "admin", json={"email": " New@Kancil.test "})
    assert r.status_code == 201
    new = _user("new@kancil.test")
    assert r.json() == {"user_id": new["user_id"]}
    assert (new["role"], new["invited"], new["groups"]) == ("member", True, [])
    entry = next(e for e in db.list_audit(limit=10) if e["action"] == "users.invite")
    assert entry["actor_email"] == "admin@kancil.test"
    assert entry["target_email"] == "new@kancil.test"


def _mailpit_url() -> str:
    """Local Supabase's mail catcher, on the port from supabase/config.toml."""
    config = tomllib.loads((Path(__file__).parents[1] / "supabase" / "config.toml").read_text())
    port = (config.get("local_smtp") or config.get("inbucket"))["port"]
    return f"http://{urlparse(settings.supabase_url).hostname}:{port}/api/v1"


def _invite_link(email: str) -> str:
    """The link in the invite email local Supabase sent to `email`, read from
    its mail catcher (Mailpit). Delivery is asynchronous, so poll for a moment."""
    mailpit = _mailpit_url()
    found: list = []
    for _ in range(25):
        found = httpx.get(f"{mailpit}/search", params={"query": f"to:{email}"}).json()["messages"]
        if found:
            break
        time.sleep(0.2)
    assert found, f"no email was sent to {email}"
    body = httpx.get(f"{mailpit}/message/{found[0]['ID']}").json()["HTML"]
    return html.unescape(re.search(r'href="([^"]+)"', body).group(1))


def test_invite_links_to_the_set_password_page(monkeypatch):
    monkeypatch.setattr(settings, "app_url", "http://localhost:3000/")   # trailing slash too
    email = f"invitee-{uuid4().hex[:8]}@kancil.test"   # Mailpit keeps earlier runs' emails
    assert _call("POST", "/users", "admin", json={"email": email}).status_code == 201
    assert "redirect_to=http://localhost:3000/set-password" in _invite_link(email)


def test_invites_are_refused_when_app_url_was_never_set_for_a_remote_supabase(monkeypatch):
    # The local default would put localhost in every invite email. Checked on
    # set_password_url itself: pointing supabase_url at a remote host during a
    # request would send the local key (login, JWKS, database) to that host.
    monkeypatch.setattr(settings, "supabase_url", "https://abc.supabase.co")
    monkeypatch.setattr(settings, "app_url", "http://localhost:3000")
    with pytest.raises(HTTPException) as e:
        admin.set_password_url()
    assert e.value.status_code == 503
    assert "APP_URL" in e.value.detail


def test_an_invite_without_a_usable_link_is_refused_before_the_email(monkeypatch):
    def unset():
        raise HTTPException(503, "APP_URL isn't set on the server")
    monkeypatch.setattr(admin, "set_password_url", unset)
    r = _call("POST", "/users", "admin", json={"email": "a@kancil.test"})
    assert r.status_code == 503
    assert _user("a@kancil.test") is None


@pytest.mark.parametrize("supabase_url, app_url, misconfigured", [
    ("http://127.0.0.1:54321", "http://localhost:3000", False),       # local dev
    ("https://abc.supabase.co", "http://localhost:3000", True),       # forgot APP_URL
    ("https://abc.supabase.co", "http://localhost:3000/", True),
    ("https://abc.supabase.co", "https://app.kancil.example", False),
    ("", "http://localhost:3000", False),                             # nothing configured yet
])
def test_what_counts_as_a_missing_app_url(monkeypatch, supabase_url, app_url, misconfigured):
    monkeypatch.setattr(settings, "supabase_url", supabase_url)
    monkeypatch.setattr(settings, "app_url", app_url)
    assert settings.invite_links_would_point_at_localhost is misconfigured


def test_set_password_url_joins_cleanly(monkeypatch):
    monkeypatch.setattr(settings, "app_url", "https://kancil.example/")
    assert admin.set_password_url() == "https://kancil.example/set-password"


def test_invite_into_a_team_as_analyst():
    assert _call("POST", "/users", "admin",
                 json={"email": "a@kancil.test", "group_id": ALPHA_ID}).status_code == 201
    assert [(g["id"], g["role"]) for g in _user("a@kancil.test")["groups"]] == [
        (ALPHA_ID, "analyst")]


def test_invite_as_viewer_keeps_the_readonly_default():
    _call("POST", "/users", "admin", json={"email": "v@kancil.test", "role": "readonly"})
    assert _user("v@kancil.test")["role"] == "readonly"


@pytest.mark.parametrize("body", [
    {"email": "not-an-email"},
    {"email": "a@kancil.test", "role": "admin"},
])
def test_invite_rejects_bad_input_and_the_admin_role(body):
    before = state()
    assert _call("POST", "/users", "admin", json=body).status_code == 422
    assert state() == before


def test_invite_an_existing_email_is_409():
    r = _call("POST", "/users", "admin", json={"email": "analyst@kancil.test"})
    assert r.status_code == 409
    assert r.json() == {"detail": "analyst@kancil.test already has an account"}


def test_invite_into_a_team_needs_groups_manage(monkeypatch):
    # admin has groups.manage, so the lookup is replaced to check the endpoint
    # doesn't rely on that
    inviter = {**db.get_principal(UID["admin"]), "permissions": ["research.read", "users.invite"]}
    monkeypatch.setattr(db, "get_principal", lambda _uid: inviter)
    r = _call("POST", "/users", "admin", json={"email": "a@kancil.test", "group_id": ALPHA_ID})
    assert r.status_code == 403
    assert _user("a@kancil.test") is None


def _inviter_with(monkeypatch, *permissions):
    inviter = {**db.get_principal(UID["admin"]), "permissions": ["research.read", *permissions]}
    monkeypatch.setattr(db, "get_principal", lambda _uid: inviter)


def test_inviting_as_analyst_needs_users_manage_before_the_email_goes_out(monkeypatch):
    # The default role is Analyst, which is set after the invite; refuse up front
    # rather than send an email and then fail
    _inviter_with(monkeypatch, "users.invite")
    r = _call("POST", "/users", "admin", json={"email": "a@kancil.test"})
    assert (r.status_code, r.json()) == (403, {"detail": "Missing permission: users.manage"})
    assert _user("a@kancil.test") is None


def test_users_invite_alone_can_invite_a_viewer(monkeypatch):
    _inviter_with(monkeypatch, "users.invite")
    r = _call("POST", "/users", "admin", json={"email": "a@kancil.test", "role": "readonly"})
    assert r.status_code == 201
    assert _user("a@kancil.test")["role"] == "readonly"


def test_inviting_into_a_team_that_does_not_exist_is_404_and_sends_nothing():
    r = _call("POST", "/users", "admin", json={
        "email": "a@kancil.test", "group_id": "c3c3c3c3-0000-0000-0000-000000000003"})
    assert (r.status_code, r.json()) == (404, {"detail": "Group not found"})
    assert _user("a@kancil.test") is None


def test_an_invite_that_fails_partway_leaves_no_account_and_can_be_retried(monkeypatch):
    def refuse(*_args):
        raise APIError({"code": "P0002", "message": "Group not found"})

    monkeypatch.setattr(db, "set_membership", refuse)
    r = _call("POST", "/users", "admin", json={"email": "a@kancil.test", "group_id": ALPHA_ID})
    assert r.status_code == 404
    assert _user("a@kancil.test") is None                     # taken back
    assert not [e for e in db.list_audit(limit=20) if e["action"] == "users.invite"
                and e["target_email"] == "a@kancil.test"]

    monkeypatch.undo()
    r = _call("POST", "/users", "admin", json={"email": "a@kancil.test", "group_id": ALPHA_ID})
    assert r.status_code == 201                               # not "already has an account"


def test_reinviting_a_pending_address_is_409_and_leaves_the_account_alone():
    assert _call("POST", "/users", "admin",
                 json={"email": "a@kancil.test", "group_id": ALPHA_ID}).status_code == 201
    before = state()
    r = _call("POST", "/users", "admin", json={"email": "A@kancil.test", "role": "readonly"})
    assert (r.status_code, r.json()) == (409, {"detail": "a@kancil.test already has an account"})
    assert state() == before


def _audit_fails(monkeypatch):
    def broken(*_args):
        raise APIError({"code": "08006", "message": "connection lost"})
    monkeypatch.setattr(db, "record_account_action", broken)


def test_an_invite_that_cant_be_logged_is_taken_back(monkeypatch):
    _audit_fails(monkeypatch)
    with pytest.raises(APIError):
        _call("POST", "/users", "admin", json={"email": "a@kancil.test"})
    assert _user("a@kancil.test") is None


def test_a_disable_that_cant_be_logged_is_undone(monkeypatch):
    _audit_fails(monkeypatch)
    with pytest.raises(APIError):
        _call("POST", f"/users/{UID['viewer']}/disable", "admin")
    assert _user("viewer@kancil.test")["disabled"] is False


@pytest.mark.parametrize("code, status_code", [
    ("email_exists", 409), ("user_already_exists", 409),
    ("signup_disabled", 422), ("email_address_invalid", 400),
])
def test_only_a_duplicate_is_reported_as_one(monkeypatch, code, status_code):
    from supabase_auth.errors import AuthApiError

    def refuse(*_args):
        raise AuthApiError("Auth said no", 422 if status_code != 400 else 400, code)

    monkeypatch.setattr(db, "invite_user", refuse)
    r = _call("POST", "/users", "admin", json={"email": "a@kancil.test"})
    assert r.status_code == status_code
    if status_code == 409:
        assert r.json() == {"detail": "a@kancil.test already has an account"}
    else:
        assert r.json() == {"detail": "Auth said no"}


def test_set_role_takes_effect_immediately():
    assert _me("viewer").json()["role"] == "readonly"           # now cached
    r = _call("PATCH", f"/users/{UID['viewer']}/role", "admin", json={"role": "member"})
    assert r.status_code == 204
    assert _me("viewer").json()["role"] == "member"             # cache was dropped


def test_a_database_refusal_becomes_403_with_its_message():
    # The router lets this through; authz_set_role refuses it
    r = _call("PATCH", f"/users/{UID['admin']}/role", "admin", json={"role": "member"})
    assert (r.status_code, r.json()) == (403, {"detail": "You cannot change your own role"})


def test_set_role_cannot_ask_for_admin():
    before = state()
    r = _call("PATCH", f"/users/{UID['viewer']}/role", "admin", json={"role": "admin"})
    assert r.status_code == 422
    assert state() == before


def test_disable_shuts_out_an_existing_session_and_enable_restores_it():
    token = token_for("viewer")
    assert _me("viewer", token).status_code == 200              # now cached
    assert _call("POST", f"/users/{UID['viewer']}/disable", "admin").status_code == 204
    r = _me("viewer", token)                                    # same token, cache dropped
    assert (r.status_code, r.json()) == (403, {"detail": "This account is disabled"})
    assert _user("viewer@kancil.test")["disabled"] is True
    entry = db.list_audit(limit=1)[0]
    assert (entry["action"], entry["target_email"]) == ("users.disable", "viewer@kancil.test")

    assert _call("POST", f"/users/{UID['viewer']}/enable", "admin").status_code == 204
    assert _me("viewer", token).status_code == 200


@pytest.mark.parametrize("router, path", [
    (news.router, "/api/news"),
    (calendar.router, "/api/calendar"),
    (tickers.router, "/api/tickers"),
    (research.router, "/api/research/NVDA"),
    (research.router, "/api/research/NVDA/sentiment"),
    (research.router, "/api/research/NVDA/sentiment-status"),
])
def test_a_disabled_account_is_refused_everywhere(router, path):
    token = token_for("viewer")
    assert _call("POST", f"/users/{UID['viewer']}/disable", "admin").status_code == 204
    r = client_for(router).get(path, headers=auth_header(token))
    assert (r.status_code, r.json()) == (403, {"detail": "This account is disabled"})


@pytest.mark.parametrize("action", ["disable", "enable"])
def test_disabling_an_unknown_user_is_404(action):
    r = _call("POST", f"/users/00000000-0000-0000-0000-00000000dead/{action}", "admin")
    assert (r.status_code, r.json()) == (404, {"detail": "User not found"})


def test_cannot_disable_yourself():
    r = _call("POST", f"/users/{UID['admin']}/disable", "admin")
    assert r.status_code == 403
    assert _user("admin@kancil.test")["disabled"] is False


def test_cannot_disable_another_admin_from_the_app(monkeypatch):
    # There is one seeded admin, and a second can only be granted from a direct
    # database session, so the lookup says the viewer is an admin
    monkeypatch.setattr(admin, "_target_role", lambda _uid: "admin")
    r = _call("POST", f"/users/{UID['viewer']}/disable", "admin")
    assert r.status_code == 403
    assert "direct database session" in r.json()["detail"]
    assert _user("viewer@kancil.test")["disabled"] is False


# ── Teams ──────────────────────────────────────────────────────────────────────

def test_list_groups():
    groups = {g["slug"]: g for g in _call("GET", "/groups", "admin").json()}
    assert sorted((m["email"], m["role"]) for m in groups["alpha"]["members"]) == [
        ("analyst@kancil.test", "analyst"), ("pm@kancil.test", "pm")]


def test_create_rename_and_delete_a_team():
    name = "admin"
    r = _call("POST", "/groups", name, json={"slug": "gamma", "name": " Gamma "})
    assert r.status_code == 201
    assert r.json()["name"] == "Gamma"
    gamma = _group("gamma")["id"]
    assert _call("PATCH", f"/groups/{gamma}", name, json={"name": "Gamma Fund"}).status_code == 204
    assert _group("gamma")["name"] == "Gamma Fund"
    assert _call("DELETE", f"/groups/{gamma}", name).status_code == 204
    assert _group("gamma") is None


@pytest.mark.parametrize("body", [{"slug": "Bad Slug", "name": "x"}, {"slug": "ok", "name": ""}])
def test_create_group_validates(body):
    assert _call("POST", "/groups", "admin", json=body).status_code == 422


def test_renaming_a_team_shows_up_in_its_members_navigation_at_once():
    assert [g["name"] for g in _me("pm").json()["groups"]] == ["Alpha"]       # now cached
    r = _call("PATCH", f"/groups/{ALPHA_ID}", "admin", json={"name": "Alpha Fund"})
    assert r.status_code == 204
    assert [g["name"] for g in _me("pm").json()["groups"]] == ["Alpha Fund"]


@pytest.mark.parametrize("method, path, body, status, detail", [
    ("POST", "/groups", {"slug": "alpha", "name": "Alpha 2"},
     409, "A team with that short name already exists"),
    ("DELETE", f"/groups/{ALPHA_ID}", None,
     409, "Remove the group's members and tickers before deleting it"),
    ("PATCH", "/groups/c3c3c3c3-0000-0000-0000-000000000003", {"name": "X"},
     404, "Group not found"),
])
def test_group_refusals_map_to_http(method, path, body, status, detail):
    r = _call(method, path, "admin", json=body)
    assert (r.status_code, r.json()["detail"]) == (status, detail)


def test_set_and_remove_members_take_effect_immediately():
    assert _me("analyst2").json()["groups"][0]["slug"] == "beta"    # now cached
    path = f"/groups/{ALPHA_ID}/members/{UID['analyst2']}"
    assert _call("PUT", path, "admin", json={"role": "pm"}).status_code in (200, 204)
    assert {(g["slug"], g["role"]) for g in _me("analyst2").json()["groups"]} == {
        ("alpha", "pm"), ("beta", "analyst")}
    assert _call("DELETE", path, "admin").status_code in (200, 204)
    assert [g["slug"] for g in _me("analyst2").json()["groups"]] == ["beta"]


def test_member_role_must_be_pm_or_analyst():
    path = f"/groups/{ALPHA_ID}/members/{UID['analyst2']}"
    assert _call("PUT", path, "admin", json={"role": "owner"}).status_code == 422


# ── Audit ──────────────────────────────────────────────────────────────────────

def test_list_audit_pages():
    _call("PATCH", f"/users/{UID['viewer']}/role", "admin", json={"role": "member"})
    first = _call("GET", "/audit?limit=1", "admin").json()
    assert len(first) == 1
    assert first[0]["action"] == "user_roles.update"
    assert first[0]["target_email"] == "viewer@kancil.test"
    older = _call("GET", f"/audit?limit=5&before={first[0]['id']}", "admin").json()
    assert older and all(e["id"] < first[0]["id"] for e in older)


@pytest.mark.parametrize("query", ["?limit=0", "?limit=501", "?before=0"])
def test_list_audit_bounds(query):
    assert _call("GET", f"/audit{query}", "admin").status_code == 422


def test_an_unexpected_database_error_is_not_hidden(monkeypatch):
    # A working database doesn't fail like this, so the call is replaced
    def broken(*_):
        raise APIError({"code": "XX000", "message": "internal", "hint": None, "details": None})
    monkeypatch.setattr(db, "set_role", broken)
    with pytest.raises(APIError):
        _call("PATCH", f"/users/{UID['viewer']}/role", "admin", json={"role": "member"})
