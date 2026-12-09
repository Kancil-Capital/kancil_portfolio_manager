"""
Keyword search (GET /api/sentiment/search): theme and sector views over stored news.
The DB is an in-memory fake with the same window and `affected` filters as the real
queries; the model's sector/region labels are faked, so FinBERT is never loaded.
"""

import math
from collections import Counter
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.sentiment_search as sentiment_search
import services.sentiment_service as sentiment_service
from core.auth import get_current_user

SECTOR_LABELS = {"Technology", "Consumer", "Energy"}
REGION_LABELS = {"China", "United States"}


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


class FakeDB:
    """tracked_tickers + articles + sentiments. `matching` marks the articles whose text
    matches the query; search_articles returns their (article, affected) pairs."""

    def __init__(self):
        self.tracked: list[dict] = []
        self.articles: dict[int, dict] = {}
        self.sentiments: list[dict] = []
        self.matching: set[int] = set()
        self.calls: Counter = Counter()

    def ticker(self, ticker, *, sector="Technology", status="tracking", ready=True,
               last_scraped=None):
        self.tracked.append({"ticker": ticker, "name": f"{ticker} Inc.", "sector": sector,
                             "status": status, "sentiment_ready": ready,
                             "last_scraped": last_scraped})

    def article(self, aid, tags, *, days_ago=1.0, timestamp=None, matches=True,
                title_match=False, rank=0.1):
        """tags: [(affected, score, confidence)]"""
        ts = timestamp or ago(days_ago)
        self.articles[aid] = {"title": f"Article {aid}", "url": f"https://example.com/{aid}",
                              "source": "CNBC", "timestamp": ts,
                              "title_match": title_match, "rank": rank}
        if matches:
            self.matching.add(aid)
        for affected, score, confidence in tags:
            self.sentiments.append({"article_id": aid, "affected": affected,
                                    "score": score, "confidence": confidence})

    def _in_window(self, aid, start, end):
        return start <= pd.Timestamp(self.articles[aid]["timestamp"]) <= end

    # ── the db.supabase functions the service calls ────────────────────────────
    def get_all_tracked_tickers(self, exclude_untracked=True):
        self.calls["tracked"] += 1
        return [r for r in self.tracked if not exclude_untracked or r["status"] != "untracked"]

    def search_articles(self, q, start, end):
        self.calls["search_articles"] += 1
        rows = []
        for s in self.sentiments:
            aid = s["article_id"]
            if aid in self.matching and self._in_window(aid, start, end):
                a = self.articles[aid]
                rows.append({"article_id": aid, "title": a["title"], "url": a["url"],
                             "source": a["source"], "a_timestamp": a["timestamp"],
                             "affected": s["affected"], "score": s["score"],
                             "confidence": s["confidence"], "rank": a["rank"],
                             "title_match": a["title_match"]})
        return sorted(rows, key=lambda r: (r["article_id"], r["affected"]))

    def get_sentiment_rows(self, affected, start, end):
        self.calls["get_sentiment_rows"] += 1
        return [dict(s, timestamp=self.articles[s["article_id"]]["timestamp"])
                for s in self.sentiments
                if s["affected"] in affected and self._in_window(s["article_id"], start, end)]


@pytest.fixture
def fake(monkeypatch):
    fake = FakeDB()
    for name in ("get_all_tracked_tickers", "search_articles", "get_sentiment_rows"):
        monkeypatch.setattr(sentiment_service.db, name, getattr(fake, name))
    monkeypatch.setattr(sentiment_service, "_model_labels",
                        lambda: (set(SECTOR_LABELS), set(REGION_LABELS)))
    return fake


def search(q="export controls", days=30, min_confidence=0.25):
    return sentiment_service.search_keyword(q, days, min_confidence)


def by_ticker(result):
    return {t.ticker: t for t in result.tickers}


# ── theme view ─────────────────────────────────────────────────────────────────

def test_article_naming_two_tickers_counts_for_both(fake):
    fake.ticker("NVDA")
    fake.ticker("AAPL")
    fake.article(1, [("NVDA", 0.5, 0.9), ("AAPL", -0.3, 0.8)])

    result = search()

    assert result.match_type == "theme"
    assert result.total_matches == 1
    rows = by_ticker(result)
    assert (rows["NVDA"].match_count, rows["AAPL"].match_count) == (1, 1)
    assert (rows["NVDA"].mean_in_matches, rows["AAPL"].mean_in_matches) == (0.5, -0.3)
    assert [(s.affected, s.kind) for s in result.articles[0].sentiments] == [
        ("NVDA", "ticker"), ("AAPL", "ticker"),  # highest confidence first
    ]


def test_gap_matches_a_hand_calculation(fake):
    fake.ticker("NVDA")
    fake.article(1, [("NVDA", 0.6, 0.9)])
    fake.article(2, [("NVDA", 0.2, 0.7)])
    for aid, score in [(3, 0.1), (4, -0.3), (5, -0.1)]:
        fake.article(aid, [("NVDA", score, 0.8)], matches=False)

    nvda = by_ticker(search())["NVDA"]

    # in matches: (0.6 + 0.2) / 2 = 0.4; other news: (0.1 - 0.3 - 0.1) / 3 = -0.1
    assert nvda.match_count == 2
    assert nvda.mean_in_matches == pytest.approx(0.4)
    assert nvda.mean_in_other_news == pytest.approx(-0.1)
    assert nvda.other_news_count == 3
    assert nvda.gap == pytest.approx(0.5)
    assert nvda.avg_confidence == pytest.approx(0.8)


def test_confidence_filter_excludes_rows_from_every_number(fake):
    fake.ticker("NVDA")
    fake.article(1, [("NVDA", 0.8, 0.9)])
    fake.article(2, [("NVDA", -1.0, 0.1)])                 # below 0.25: ignored
    fake.article(3, [("NVDA", 0.2, 0.6)], matches=False)
    fake.article(4, [("NVDA", -1.0, 0.2)], matches=False)  # below 0.25: ignored

    nvda = by_ticker(search(min_confidence=0.25))["NVDA"]

    assert (nvda.match_count, nvda.mean_in_matches) == (1, 0.8)
    assert (nvda.other_news_count, nvda.mean_in_other_news) == (1, 0.2)
    assert nvda.gap == pytest.approx(0.6)


def test_other_news_excludes_every_matching_article(fake):
    fake.ticker("NVDA")
    fake.ticker("AAPL")
    fake.article(1, [("NVDA", 0.9, 0.9)])
    # Matches through AAPL; its NVDA row is below the threshold, so it counts for
    # neither side: still a matching article, never "other news"
    fake.article(2, [("AAPL", 0.1, 0.9), ("NVDA", -0.9, 0.2)])
    fake.article(3, [("NVDA", 0.1, 0.9)], matches=False)

    nvda = by_ticker(search())["NVDA"]

    assert nvda.match_count == 1
    assert (nvda.other_news_count, nvda.mean_in_other_news) == (1, 0.1)


def test_gap_is_none_when_ticker_has_no_other_news(fake):
    fake.ticker("NVDA")
    fake.article(1, [("NVDA", 0.4, 0.9)])

    nvda = by_ticker(search())["NVDA"]

    assert nvda.mean_in_other_news is None
    assert nvda.gap is None
    assert nvda.other_news_count == 0


def test_sectors_and_regions_go_to_related_never_tickers(fake):
    fake.ticker("NVDA")
    fake.article(1, [("Technology", 0.3, 0.6), ("China", -0.5, 0.5), ("NVDA", 0.2, 0.9)])
    fake.article(2, [("Technology", 0.1, 0.6)])

    result = search()

    assert [t.ticker for t in result.tickers] == ["NVDA"]
    assert [(r.name, r.kind, r.match_count, r.mean) for r in result.related] == [
        ("Technology", "sector", 2, 0.2),
        ("China", "region", 1, -0.5),
    ]
    kinds = {s.affected: s.kind for a in result.articles for s in a.sentiments}
    assert kinds == {"Technology": "sector", "China": "region", "NVDA": "ticker"}


def test_untracked_and_unknown_tickers_are_left_out(fake):
    fake.ticker("NVDA")
    fake.ticker("AMD", status="untracked")
    fake.article(1, [("NVDA", 0.2, 0.9), ("AMD", 0.5, 0.9), ("GOOGL", 0.4, 0.9)])

    result = search()

    assert [t.ticker for t in result.tickers] == ["NVDA"]
    assert result.related == []
    kinds = {s.affected: s.kind for s in result.articles[0].sentiments}
    assert kinds == {"NVDA": "ticker", "AMD": "other", "GOOGL": "other"}
    # the baseline only asks for tracked tickers found in the matches
    assert fake.calls["get_sentiment_rows"] == 1


def test_pending_ticker_is_flagged(fake):
    fake.ticker("NVDA")
    fake.ticker("MU", ready=False)
    fake.article(1, [("NVDA", 0.2, 0.9), ("MU", 0.4, 0.9)])

    rows = by_ticker(search())

    assert rows["MU"].pending is True
    assert rows["NVDA"].pending is False


def test_matching_does_not_depend_on_min_confidence(fake):
    # Article 2's only tag is below 0.5: at 0.5 it still matches and is listed, with
    # no sentiments, but it no longer feeds any number
    fake.ticker("NVDA")
    fake.article(1, [("NVDA", 0.4, 0.9)], days_ago=1)
    fake.article(2, [("NVDA", -0.6, 0.3)], days_ago=2)

    loose, strict = search(min_confidence=0.25), search(min_confidence=0.5)

    for result in (loose, strict):
        assert result.total_matches == 2
        assert sum(d.count for d in result.daily) == 2
        assert sorted(a.id for a in result.articles) == ["1", "2"]
    assert {a.id: len(a.sentiments) for a in strict.articles} == {"1": 1, "2": 0}
    assert by_ticker(loose)["NVDA"].match_count == 2
    assert by_ticker(strict)["NVDA"].match_count == 1


def test_articles_rank_title_match_then_rank_then_newest(fake):
    fake.ticker("NVDA")
    fake.article(1, [("NVDA", 0.1, 0.9)], rank=0.9, days_ago=1)
    fake.article(2, [("NVDA", 0.1, 0.9)], rank=0.1, title_match=True, days_ago=3)
    fake.article(3, [("NVDA", 0.1, 0.9)], rank=0.5, days_ago=1)
    fake.article(4, [("NVDA", 0.1, 0.9)], rank=0.5, days_ago=0.5)

    ids = [a.id for a in search().articles]

    assert ids == ["2", "1", "4", "3"]


def test_tickers_sorted_by_match_count(fake):
    for t in ("AAPL", "NVDA", "MU"):
        fake.ticker(t)
    fake.article(1, [("NVDA", 0.1, 0.9), ("MU", 0.1, 0.9)])
    fake.article(2, [("NVDA", 0.1, 0.9), ("AAPL", 0.1, 0.9)])
    fake.article(3, [("NVDA", 0.1, 0.9), ("MU", 0.1, 0.9)])

    assert [t.ticker for t in search().tickers] == ["NVDA", "MU", "AAPL"]


def test_daily_covers_every_utc_date_in_the_window(fake):
    fake.ticker("NVDA")
    fake.article(1, [("NVDA", 0.1, 0.9)], days_ago=1)
    fake.article(2, [("NVDA", 0.1, 0.9)], days_ago=1)

    daily = search(days=7).daily

    dates = [d.date for d in daily]
    today = datetime.now(timezone.utc).date()
    assert dates == [str(today - timedelta(days=n)) for n in range(7, -1, -1)]
    assert sum(d.count for d in daily) == 2
    assert all(d.count == 0 for d in daily if d.date != ago(1)[:10])


def test_mixed_iso8601_timestamps_parse_as_utc(fake):
    fake.ticker("NVDA")
    two_days = datetime.now(timezone.utc) - timedelta(days=2)
    five_days = datetime.now(timezone.utc) - timedelta(days=5)
    # fractional seconds first, then whole seconds: one inferred format can't read both
    fake.article(1, [("NVDA", 0.2, 0.9)],
                 timestamp=two_days.strftime("%Y-%m-%dT%H:%M:%S.") + "1733+00:00")
    fake.article(2, [("NVDA", 0.4, 0.9)],
                 timestamp=five_days.strftime("%Y-%m-%dT%H:%M:%S+00:00"))

    result = search()

    assert result.total_matches == 2
    assert all(a.timestamp.utcoffset() == timedelta(0) for a in result.articles)
    counted = {d.date: d.count for d in result.daily if d.count}
    assert counted == {str(two_days.date()): 1, str(five_days.date()): 1}


def test_no_matches_gives_empty_lists_and_zero_days(fake):
    fake.ticker("NVDA", last_scraped=ago(1))

    result = search(days=7)

    assert result.total_matches == 0
    assert result.tickers == result.related == result.articles == []
    assert len(result.daily) == 8 and all(d.count == 0 for d in result.daily)
    assert fake.calls == {"tracked": 1, "search_articles": 1}  # no baseline needed


def test_theme_uses_one_search_and_one_baseline_query(fake):
    for t in ("NVDA", "AAPL", "MU"):
        fake.ticker(t)
    fake.article(1, [("NVDA", 0.1, 0.9), ("AAPL", 0.1, 0.9), ("MU", 0.1, 0.9)])

    search()

    assert fake.calls == {"tracked": 1, "search_articles": 1, "get_sentiment_rows": 1}


def test_last_updated_is_latest_scrape_of_tracked_tickers(fake):
    fake.ticker("NVDA", last_scraped="2026-11-27T15:35:00+00:00")
    fake.ticker("AAPL", last_scraped="2026-11-28T07:03:08.1733+00:00")
    fake.ticker("MU", last_scraped=None)
    fake.ticker("AMD", status="untracked", last_scraped="2026-12-01T00:00:00+00:00")

    assert search().last_updated == datetime(2026, 11, 28, 7, 3, 8, 173300, tzinfo=timezone.utc)


def test_last_updated_is_none_when_nothing_was_scraped(fake):
    fake.ticker("MU", ready=False)
    assert search().last_updated is None


# ── sector view ────────────────────────────────────────────────────────────────

@pytest.fixture
def tech_sector(fake):
    fake.ticker("NVDA")
    fake.ticker("ASML")
    fake.ticker("MU", ready=False)
    fake.ticker("XOM", sector="Energy")
    fake.article(1, [("NVDA", 0.8, 0.9)], days_ago=1, matches=False)
    fake.article(2, [("NVDA", 0.4, 0.9)], days_ago=20, matches=False)
    fake.article(3, [("ASML", 0.5, 0.9)], days_ago=2, matches=False)
    fake.article(4, [("ASML", 0.3, 0.9)], days_ago=5, matches=False)
    fake.article(5, [("ASML", -0.2, 0.9)], days_ago=10, matches=False)
    fake.article(6, [("ASML", -1.0, 0.1)], days_ago=3, matches=False)  # below 0.25
    fake.article(7, [("Technology", 0.1, 0.6)], days_ago=4, matches=False)
    fake.article(8, [("XOM", 0.9, 0.9)], days_ago=1, matches=False)    # another sector
    return fake


def test_sector_view_numbers(tech_sector):
    result = search("Technology", days=30)

    assert result.match_type == "sector"
    rows = {r.ticker: r for r in result.sector_rows}
    assert list(rows) == ["ASML", "NVDA", "MU"]  # by article_count, highest first
    # ASML: mean (0.5 + 0.3 - 0.2) / 3 = 0.2; trend (0.5 + 0.3) / 2 - (-0.2) = 0.6
    assert rows["ASML"].mean == pytest.approx(0.2)
    assert rows["ASML"].article_count == 3
    assert rows["ASML"].trend_7d == pytest.approx(0.6)
    # NVDA: mean (0.8 + 0.4) / 2 = 0.6; vs the other names with data (ASML): 0.6 - 0.2
    assert rows["NVDA"].mean == pytest.approx(0.6)
    assert rows["NVDA"].vs_sector == pytest.approx(0.4)
    assert rows["ASML"].vs_sector == pytest.approx(-0.4)
    assert result.sector.sectors == ["Technology"]
    assert result.sector.model_label == "Technology"
    assert (result.sector.article_count, result.sector.mean) == (1, 0.1)
    # every article in the window naming the sector's tickers or its label, any
    # confidence: 1-7 (XOM is another sector)
    assert result.total_matches == 7
    assert tech_sector.calls == {"tracked": 1, "get_sentiment_rows": 1}  # no search RPC


def test_sector_trend_and_vs_sector_none_cases(tech_sector):
    rows = {r.ticker: r for r in search("Technology", days=30).sector_rows}

    # NVDA has news this week but none in the week before
    assert rows["NVDA"].trend_7d is None
    # MU has no news at all
    mu = rows["MU"]
    assert (mu.mean, mu.avg_confidence, mu.trend_7d, mu.vs_sector) == (None, None, None, None)
    assert (mu.article_count, mu.pending) == (0, True)


def test_vs_sector_is_none_with_no_other_names_with_data(fake):
    fake.ticker("NVDA")
    fake.ticker("MU", ready=False)
    fake.article(1, [("NVDA", 0.5, 0.9)], matches=False)

    rows = {r.ticker: r for r in search("Technology").sector_rows}

    assert rows["NVDA"].mean == 0.5
    assert rows["NVDA"].vs_sector is None


def test_sector_trend_uses_14_days_even_when_days_is_7(tech_sector):
    rows = {r.ticker: r for r in search("Technology", days=7).sector_rows}

    assert rows["ASML"].trend_7d == pytest.approx(0.6)
    assert rows["ASML"].mean == pytest.approx(0.4)  # mean itself stays within 7 days
    assert rows["NVDA"].mean == pytest.approx(0.8)


def test_sector_total_matches_does_not_depend_on_min_confidence(tech_sector):
    loose, strict = search("Technology", min_confidence=0.25), search("Technology",
                                                                      min_confidence=0.95)
    assert loose.total_matches == strict.total_matches == 7
    assert all(r.mean is None for r in strict.sector_rows)


def test_sector_without_a_model_label(fake):
    fake.ticker("NEM", sector="Basic Materials")
    fake.article(1, [("NEM", 0.3, 0.9)], matches=False)

    result = search("basic materials")

    assert result.match_type == "sector"
    assert result.sector.model_label is None
    assert (result.sector.article_count, result.sector.mean) == (0, None)
    assert result.sector_rows[0].mean == 0.3


def test_model_label_covers_every_sector_mapping_to_it(fake):
    fake.ticker("AMZN", sector="Consumer Cyclical")
    fake.ticker("KO", sector="Consumer Defensive")
    fake.ticker("NVDA")

    result = search("consumer")

    assert result.match_type == "sector"
    assert result.sector.sectors == ["Consumer Cyclical", "Consumer Defensive"]
    assert result.sector.model_label == "Consumer"
    assert sorted(r.ticker for r in result.sector_rows) == ["AMZN", "KO"]


@pytest.mark.parametrize("q, expected", [
    ("Technology", ["Technology"]),          # exact
    ("technology", ["Technology"]),          # case-insensitive
    ("Tech", ["Technology"]),                # unique prefix
    ("Consumer", ["Consumer Cyclical", "Consumer Defensive"]),  # model label
    ("Consumer C", ["Consumer Cyclical"]),   # unique prefix with a space
    ("Cons", []),                            # prefix of two sectors: ambiguous → theme
    ("Te", []),                              # prefix under 3 characters
    ("Energy", []),                          # a model label with no tracked sector
    ("tariff", []),
])
def test_match_sectors(q, expected):
    tracked = {"Technology", "Consumer Cyclical", "Consumer Defensive", "Basic Materials"}
    assert sentiment_service._match_sectors(q, tracked, SECTOR_LABELS) == expected


def test_sector_map_targets_real_model_labels():
    # The real labels, from core.sentiment (imports torch but loads no model)
    sector_labels, region_labels = sentiment_service._model_labels()
    assert set(sentiment_service.YF_SECTOR_TO_MODEL.values()) <= sector_labels
    assert "China" in region_labels and not sector_labels & region_labels


# ── no NaN anywhere ────────────────────────────────────────────────────────────

def floats(value):
    if isinstance(value, float):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from floats(v)
    elif isinstance(value, list):
        for v in value:
            yield from floats(v)


@pytest.mark.parametrize("q", ["export controls", "Technology"])
def test_no_nan_in_output(tech_sector, q):
    # Sparse data on purpose: tickers with no other news, MU with no news at all
    tech_sector.ticker("AAPL")
    tech_sector.article(20, [("AAPL", 0.2, 0.9), ("China", 0.1, 0.4)])

    result = search(q, days=7)

    values = list(floats(result.model_dump()))
    assert values and not any(math.isnan(v) or math.isinf(v) for v in values)
    assert "NaN" not in result.model_dump_json()


# ── router ─────────────────────────────────────────────────────────────────────

def make_client(user=None):
    app = FastAPI()
    app.include_router(sentiment_search.router)
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_401_without_a_token(fake):
    response = make_client().get("/api/sentiment/search", params={"q": "tariff"})
    assert response.status_code == 401
    assert fake.calls == {}


@pytest.mark.parametrize("params", [
    {"q": ""},
    {"q": "   "},
    {"q": "x" * 101},
    {"q": "tariff", "days": 14},
    {"q": "tariff", "min_confidence": 1.5},
])
def test_422_for_invalid_params(fake, params):
    response = make_client({"email": "a@kancil.test"}).get("/api/sentiment/search", params=params)
    assert response.status_code == 422
    assert fake.calls == {}


def test_query_is_stripped_and_defaults_apply(fake):
    fake.ticker("NVDA")
    fake.article(1, [("NVDA", 0.4, 0.9)])

    response = make_client({"email": "a@kancil.test"}).get(
        "/api/sentiment/search", params={"q": "  export controls  "}
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["query"], body["days"], body["min_confidence"]) == ("export controls", 30, 0.25)
    assert body["tickers"][0]["ticker"] == "NVDA"
