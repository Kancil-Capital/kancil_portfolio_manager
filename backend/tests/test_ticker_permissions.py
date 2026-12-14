"""
PATCH and DELETE on /api/tickers/{ticker} (issues #12, #6): the user who added
the ticker, by user id, while they still have tickers.create; or anyone with
tickers.manage_any (admin). Roles in the token are never read (see
test_authz.py for a role a user gave themselves).

Against local Supabase: seed.sql's NVDA was added by analyst@ and AAPL has no
owner. restore_tickers puts both back after each test.
"""

from uuid import UUID

import pytest

import db.supabase as db
import routers.tickers as tickers
from core.authz import _parse_principal
from tests.helpers import SEEDED_IDS, auth_header, client_for, make_token, token_for

ANALYST_ID = SEEDED_IDS["analyst"]


@pytest.fixture(autouse=True)
def _restore(restore_tickers):
    """PATCH and DELETE change seed.sql's tickers; put them back afterwards."""


def principal(name: str):
    """A seeded user's principal, as the database reports it."""
    return _parse_principal(db.get_principal(SEEDED_IDS[name]), f"{name}@kancil.test")


def patch(name: str, ticker: str = "nvda"):
    return client_for(tickers.router).patch(
        f"/api/tickers/{ticker}", json={"status": "held"}, headers=auth_header(token_for(name)))


def delete(name: str, ticker: str = "nvda"):
    return client_for(tickers.router).delete(
        f"/api/tickers/{ticker}", headers=auth_header(token_for(name)))


# ── The rule ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, allowed", [
    ("analyst", True),    # added it
    ("pm", False),        # same group, didn't add it
    ("analyst2", False),
    ("viewer", False),
    ("admin", True),      # tickers.manage_any
])
def test_can_manage(name, allowed):
    assert tickers._can_manage(db.get_tracked_ticker("NVDA"), principal(name)) is allowed


def test_ownership_is_by_user_id_not_email():
    # The pm's email on a row the analyst's account added: not the pm's
    row = {"added_by": "pm@kancil.test", "added_by_user_id": ANALYST_ID}
    assert tickers._can_manage(row, principal("pm")) is False
    # An owner id stored as a UUID object matches too
    assert tickers._can_manage({"added_by_user_id": UUID(ANALYST_ID)}, principal("analyst"))


def test_ticker_with_no_owner_needs_manage_any():
    aapl = db.get_tracked_ticker("AAPL")
    assert aapl["added_by_user_id"] is None
    assert tickers._can_manage(aapl, principal("analyst")) is False
    assert tickers._can_manage(aapl, principal("admin")) is True


@pytest.fixture
def analyst_demoted_to_viewer():
    """The admin makes the analyst a Viewer in the database; undone afterwards."""
    db.set_role(SEEDED_IDS["admin"], ANALYST_ID, "readonly")
    yield
    db.set_role(SEEDED_IDS["admin"], ANALYST_ID, "member")


def test_an_owner_demoted_to_viewer_loses_it(analyst_demoted_to_viewer):
    r = patch("analyst")
    assert r.status_code == 403
    assert db.get_tracked_ticker("NVDA")["status"] == "tracking"


# ── Endpoints ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, expected", [
    ("analyst", 200), ("admin", 200), ("pm", 403), ("analyst2", 403), ("viewer", 403),
])
def test_patch_status(name, expected):
    r = patch(name)
    assert r.status_code == expected
    assert db.get_tracked_ticker("NVDA")["status"] == ("held" if expected == 200 else "tracking")
    if expected == 200:
        assert r.json()["can_manage"] is True


@pytest.mark.parametrize("name, expected", [
    ("analyst", 204), ("admin", 204), ("pm", 403), ("analyst2", 403), ("viewer", 403),
])
def test_delete(name, expected):
    assert delete(name).status_code == expected
    assert (db.get_tracked_ticker("NVDA") is None) == (expected == 204)


@pytest.mark.parametrize("legacy", ["BRK B", "A" * 16])
def test_a_row_saved_before_symbol_checks_can_still_be_changed_and_removed(legacy):
    db.get_client().table("tracked_tickers").insert(
        {"ticker": legacy, "name": "Old row", "status": "tracking"}).execute()
    assert patch("admin", legacy.lower()).status_code == 200
    assert db.get_tracked_ticker(legacy)["status"] == "held"
    assert delete("admin", legacy).status_code == 204
    assert db.get_tracked_ticker(legacy) is None


@pytest.mark.parametrize("raw", ["NV%20DA", "A" * 16, "%24%24"])
def test_patch_and_delete_of_a_symbol_nobody_tracks_is_404(raw):
    assert patch("admin", raw).status_code == 404
    assert delete("admin", raw).status_code == 404
    assert db.get_tracked_ticker("NVDA") is not None


def test_a_ticker_deleted_during_the_update_is_404_not_500(monkeypatch):
    real = db.get_tracked_ticker
    calls = []

    def vanishing(symbol):
        calls.append(symbol)
        return real(symbol) if len(calls) == 1 else None    # gone by the re-read

    monkeypatch.setattr(db, "get_tracked_ticker", vanishing)
    assert patch("analyst").status_code == 404


def test_unknown_ticker_is_404():
    assert patch("admin", "zzzz").status_code == 404
    assert delete("admin", "zzzz").status_code == 404


def test_without_research_read_nothing_is_reachable(monkeypatch):
    # Every real role has research.read, so the lookup is replaced for this one
    monkeypatch.setattr(db, "get_principal", lambda uid: {
        "user_id": uid, "role": "readonly", "permissions": [], "groups": []})
    client = client_for(tickers.router)
    headers = auth_header(make_token())
    assert client.get("/api/tickers", headers=headers).status_code == 403
    r = client.patch("/api/tickers/nvda", json={"status": "held"}, headers=headers)
    assert r.status_code == 403
    assert db.get_tracked_ticker("NVDA")["status"] == "tracking"


# ── The list says what the caller can do ───────────────────────────────────────

@pytest.mark.parametrize("name, can_manage_nvda, can_manage_aapl", [
    ("analyst", True, False), ("pm", False, False), ("viewer", False, False),
    ("admin", True, True),
])
def test_list_reports_can_manage(name, can_manage_nvda, can_manage_aapl):
    r = client_for(tickers.router).get("/api/tickers", headers=auth_header(token_for(name)))
    assert r.status_code == 200
    rows = {t["ticker"]: t for t in r.json()}
    assert rows["NVDA"]["can_manage"] is can_manage_nvda
    assert rows["AAPL"]["can_manage"] is can_manage_aapl
    assert "added_by_user_id" not in rows["NVDA"]


def test_existing_symbol_only_normalises():
    assert tickers._existing_symbol(" brk b ") == "BRK B"
    assert tickers._existing_symbol("nvda") == "NVDA"
