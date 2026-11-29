"""
routers/groups.py: group watchlists (issue #9).

The database side (RLS, no direct writes) is in supabase/tests/03_group_tickers.sql.
These check the API: who may read and edit which group's list, that reads run
as the user, and that new symbols are tracked once.
"""

import pytest

import db.supabase as db
from routers import groups
from tests.helpers import ALPHA_ID, BETA_ID, SEEDED, auth_header, client_for, token_for


class FakeGroupTickers:
    """In-memory group_tickers. `reads` records the token each read ran as."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict] = {}
        self.reads: list[str] = []

    def list_group_tickers(self, access_token: str, group_id: str) -> list[dict]:
        self.reads.append(access_token)
        return [dict(r, tracked_tickers={"name": f"{r['ticker']} Inc.", "sentiment_ready": True})
                for (g, _), r in self.rows.items() if g == group_id]

    def add_group_ticker(self, group_id, ticker, user_id, email):
        if (group_id, ticker) in self.rows:
            return None
        row = {"ticker": ticker, "added_by": email, "added_by_user_id": user_id,
               "added_at": "2026-11-29T12:00:00+00:00"}
        self.rows[(group_id, ticker)] = row
        return dict(row)

    def remove_group_ticker(self, group_id, ticker) -> bool:
        return self.rows.pop((group_id, ticker), None) is not None


@pytest.fixture
def lists(monkeypatch, fake_db, principals) -> FakeGroupTickers:
    fake = FakeGroupTickers()
    for name in ("list_group_tickers", "add_group_ticker", "remove_group_ticker"):
        monkeypatch.setattr(db, name, getattr(fake, name))
    fake_db.add_ticker("NVDA", name="NVIDIA Corporation", sentiment_ready=True)
    fake_db.add_ticker("ASML", name="ASML Holding N.V.")
    fake.add_group_ticker(ALPHA_ID, "NVDA", SEEDED["analyst"]["user_id"], "analyst@kancil.test")
    fake.add_group_ticker(BETA_ID, "NVDA", SEEDED["analyst2"]["user_id"], "analyst2@kancil.test")
    return fake


@pytest.fixture
def created(monkeypatch, fake_db) -> list[str]:
    """Stands in for the research route's create path; records what it tracked."""
    calls: list[str] = []

    def fake_create(ticker: str, added_by: str | None = None) -> dict:
        calls.append(ticker)
        fake_db.add_ticker(ticker, name=f"{ticker} Corp", added_by=added_by)
        return fake_db.get_tracked_ticker(ticker)

    monkeypatch.setattr(groups, "_get_or_create_ticker", fake_create)
    return calls


def _call(method: str, path: str, name: str, **kw):
    headers = auth_header(token_for(name))
    return client_for(groups.router).request(method, path, headers=headers, **kw)


def _list(name: str, group: str = ALPHA_ID):
    return _call("GET", f"/api/groups/{group}/tickers", name)


def _add(name: str, ticker: str, group: str = ALPHA_ID):
    return _call("POST", f"/api/groups/{group}/tickers", name, json={"ticker": ticker})


def _remove(name: str, ticker: str, group: str = ALPHA_ID):
    return _call("DELETE", f"/api/groups/{group}/tickers/{ticker}", name)


# ── Who may do what ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, read, edit", [
    ("pm", 200, True),
    ("analyst", 200, True),     # same rights as the PM (CTO, 22 Nov)
    ("cio", 200, False),        # View-as: reads every group, edits none
    ("analyst2", 403, False),   # Beta can't see Alpha
    ("admin", 403, False),
    ("viewer", 403, False),
])
def test_alpha_list_access_matrix(lists, created, name, read, edit):
    assert _list(name).status_code == read
    assert _add(name, "ASML").status_code == (201 if edit else 403)
    assert _remove(name, "NVDA").status_code == (204 if edit else 403)


def test_without_a_token_is_401(lists):
    client = client_for(groups.router)
    assert client.get(f"/api/groups/{ALPHA_ID}/tickers").status_code == 401
    r = client.post(f"/api/groups/{ALPHA_ID}/tickers", json={"ticker": "ASML"})
    assert r.status_code == 401


def test_cio_reads_beta_too(lists):
    r = _list("cio", BETA_ID)
    assert r.status_code == 200
    assert [t["ticker"] for t in r.json()] == ["NVDA"]


# ── Reads ──────────────────────────────────────────────────────────────────────

def test_list_returns_the_group_rows_with_shared_ticker_data(lists):
    r = _list("analyst")
    assert r.status_code == 200
    assert r.json() == [{
        "ticker": "NVDA", "name": "NVDA Inc.", "added_by": "analyst@kancil.test",
        "added_by_user_id": SEEDED["analyst"]["user_id"],
        "added_at": "2026-11-29T12:00:00+00:00", "sentiment_ready": True,
    }]


def test_reads_run_as_the_caller(lists):
    token = token_for("pm")
    client_for(groups.router).get(f"/api/groups/{ALPHA_ID}/tickers", headers=auth_header(token))
    assert lists.reads == [token]


def test_a_malformed_group_id_is_422(lists):
    assert _call("GET", "/api/groups/alpha/tickers", "pm").status_code == 422


# ── Adding ─────────────────────────────────────────────────────────────────────

def test_add_a_tracked_ticker(lists, created):
    r = _add("analyst", "asml")
    assert r.status_code == 201
    assert r.json()["ticker"] == "ASML"
    assert r.json()["name"] == "ASML Holding N.V."
    assert r.json()["added_by"] == "analyst@kancil.test"
    assert r.json()["added_by_user_id"] == SEEDED["analyst"]["user_id"]
    assert created == []                       # already tracked: no new data pull
    assert (ALPHA_ID, "ASML") in lists.rows
    assert (BETA_ID, "ASML") not in lists.rows


def test_add_a_new_symbol_tracks_it_once(lists, created, fake_db):
    assert _add("pm", "AMZN").status_code == 201
    assert _add("analyst2", "AMZN", BETA_ID).status_code == 201
    assert created == ["AMZN"]
    assert fake_db.tracked_tickers["AMZN"]["added_by"] == "pm@kancil.test"


def test_add_a_new_symbol_needs_tickers_create(lists, created, monkeypatch):
    no_create = {**SEEDED["analyst"], "permissions": ["research.read"]}
    monkeypatch.setattr(db, "get_principal", lambda _uid: no_create)
    r = _add("analyst", "AMZN")
    assert r.status_code == 403
    assert r.json() == {"detail": "Missing permission: tickers.create"}
    assert created == []
    assert _add("analyst", "ASML").status_code == 201   # tracked already: fine


def test_add_twice_is_409(lists, created):
    r = _add("analyst", "NVDA")
    assert r.status_code == 409
    assert r.json() == {"detail": "NVDA is already on this group's list"}


@pytest.mark.parametrize("symbol", ["", "nv da", "../etc", "A" * 16, "<script>"])
def test_add_rejects_invalid_symbols(lists, created, symbol):
    assert _add("analyst", symbol).status_code == 422
    assert created == []


# ── Removing ───────────────────────────────────────────────────────────────────

def test_remove_only_touches_this_group(lists, fake_db):
    assert _remove("analyst", "nvda").status_code == 204
    assert (ALPHA_ID, "NVDA") not in lists.rows
    assert (BETA_ID, "NVDA") in lists.rows
    assert "NVDA" in fake_db.tracked_tickers   # shared data stays


def test_remove_a_ticker_not_on_the_list_is_404(lists):
    r = _remove("analyst", "ASML")
    assert r.status_code == 404
    assert r.json() == {"detail": "ASML is not on this group's list"}


# ── db helpers ─────────────────────────────────────────────────────────────────

def test_user_client_acts_as_the_user(monkeypatch):
    from core.config import settings
    made = []
    monkeypatch.setattr(db, "SyncPostgrestClient", lambda url, **kw: made.append((url, kw)) or "c")
    monkeypatch.setattr(settings, "supabase_publishable_key", "pk-test")
    assert db.user_client("user-token") == "c"
    assert made == [(f"{settings.supabase_url}/rest/v1",
                     {"headers": {"apikey": "pk-test", "Authorization": "Bearer user-token"}})]


def test_user_client_needs_the_publishable_key(monkeypatch):
    from core.config import settings
    monkeypatch.setattr(settings, "supabase_publishable_key", "")
    with pytest.raises(RuntimeError, match="SUPABASE_PUBLISHABLE_KEY"):
        db.user_client("token")


def test_user_client_is_blocked_in_tests(monkeypatch):
    from core.config import settings
    monkeypatch.setattr(settings, "supabase_publishable_key", "pk-test")
    with pytest.raises(RuntimeError, match="must not reach Supabase"):
        db.list_group_tickers("token", ALPHA_ID)
