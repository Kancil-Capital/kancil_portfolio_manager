"""
Every endpoint is behind a permission (issue #6).

Walks every HTTP route of every router main.py serves and checks that a caller
with no permissions gets 403 and one without a token gets 401. Every real role
has research.read, so the no-permissions caller is injected; restore_tickers
undoes anything a route that wrongly let them through would have changed.
A new endpoint without a permission check fails here. GET /api/me is the one
exception for signed-in users (everyone needs it to learn what they may do), and
GET /api/health the one public endpoint.
"""

import re
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute

import db.supabase as db
from core import authz
from routers import (
    admin,
    calendar,
    groups,
    me,
    news,
    overview,
    research,
    screener,
    sentiment_search,
    tickers,
    valuation,
)
from tests.helpers import SEEDED_IDS, auth_header, client_for, make_token, token_for


@pytest.fixture(autouse=True)
def _restore(restore_tickers):
    pass

ROUTERS = [research.router, calendar.router, news.router, tickers.router, me.router,
           groups.router, overview.router, admin.router, screener.router,
           sentiment_search.router, valuation.router]
OPEN_TO_EVERY_USER = {"getMe"}
PUBLIC = {("GET", "/api/health")}

ROUTES = [r for router in ROUTERS for r in router.routes if isinstance(r, APIRoute)]


def test_a_disabled_account_is_refused_on_the_shared_research_routes_too():
    """The ticker, research, news and calendar routes used to need only a valid
    token, so a token issued before an account was disabled kept working there."""
    token = token_for("viewer")
    client = client_for(*ROUTERS)
    assert client.get("/api/tickers", headers=auth_header(token)).status_code == 200
    db.set_banned(SEEDED_IDS["viewer"], True)
    try:
        authz.invalidate_principal(SEEDED_IDS["viewer"])          # what the admin console does
        for path in ("/api/tickers", "/api/tickers/symbols", "/api/news", "/api/calendar"):
            r = client.get(path, headers=auth_header(token))
            assert (r.status_code, r.json()) == (403, {"detail": "This account is disabled"}), path
    finally:
        db.set_banned(SEEDED_IDS["viewer"], False)
        authz.invalidate_principal(SEEDED_IDS["viewer"])
    assert client.get("/api/tickers", headers=auth_header(token)).status_code == 200


def _url(path: str) -> str:
    # A well-formed value for every path parameter, so the request gets as far as
    # the permission check (a UUID wherever one fits, which also works as a ticker)
    return re.sub(r"\{[^}]+\}", lambda m: "NVDA" if "ticker" in m.group(0) else str(uuid4()), path)


def _requests():
    for route in ROUTES:
        for method in sorted(route.methods - {"HEAD"}):
            yield pytest.param(method, route, id=f"{method} {route.path}")


def _call(method: str, route: APIRoute, headers: dict):
    return client_for(*ROUTERS).request(method, _url(route.path), headers=headers, json={})


@pytest.fixture
def no_permissions(monkeypatch):
    monkeypatch.setattr(db, "get_principal", lambda uid: {
        "user_id": uid, "role": "readonly", "permissions": [], "groups": []})


def _endpoints(routes) -> set[tuple[str, str]]:
    return {(m, r.path) for r in routes if isinstance(r, APIRoute) for m in r.methods - {"HEAD"}}


def test_every_endpoint_main_serves_is_checked_here():
    import main
    missing = _endpoints(main.app.routes) - _endpoints(ROUTES) - PUBLIC
    assert not missing, f"add their routers to ROUTERS: {sorted(missing)}"


@pytest.mark.parametrize("method, route", list(_requests()))
def test_no_permissions_means_403(no_permissions, method, route):
    r = _call(method, route, auth_header(make_token()))
    if route.operation_id in OPEN_TO_EVERY_USER:
        assert r.status_code == 200
    else:
        assert r.status_code == 403, r.text


@pytest.mark.parametrize("method, route", list(_requests()))
def test_no_token_means_401(method, route):
    assert _call(method, route, {}).status_code == 401


# ── The role × endpoint matrix for the shared research endpoints ───────────────

READS = ["/api/tickers", "/api/tickers/symbols", "/api/research/NVDA/sentiment-status"]


@pytest.mark.parametrize("name", ["admin", "pm", "analyst", "analyst2", "viewer"])
def test_every_role_can_read_shared_research(name):
    # seed.sql's NVDA, which is already scraped
    client = client_for(*ROUTERS)
    for path in READS:
        r = client.get(path, headers=auth_header(token_for(name)))
        assert r.status_code == 200, (path, r.text)
