"""
Keyword search (GET /api/sentiment/search), against local Supabase.

The SQL side (grants, search_path, the tsquery edge cases) is also checked in
supabase/tests/07_keyword_search.sql. Here: the db layer, the service and the
router, on real rows.

Test data stays out of the way of real data: every article has a test:// URL and
a timestamp around January 2001, matches only made-up words (zqvortex, zqbulk),
and is tagged with test-only tickers (ZZK*), which restore_tickers adds and
removes around each test. Only rows this module inserted are deleted. Service and
router tests freeze "now" at NOW, so their windows land on the 2001 data.

The corpus (NOW = 2001-01-31 12:00 UTC; the 30-day window starts 2001-01-02):

    article  date (2001)   text match     tags (affected score/confidence)
    a1       01-20 10:00   zqvortex title ZZKA .6/.9  ZZKB -.4/.8  ZZKU .5/.9
                                          Technology .3/.4  China .2/.3
    a2       01-21 10:00   zqvortex body  ZZKA .2/.2  ZZKB .5/.6
    a3       01-03 10:00   zqvortex title ZZKA .4/.7
    a4       2000-12-15    zqvortex title ZZKA 1.0/.9      (before the 30-day window)
    a5       01-20 11:00   zqvortex title (no tags: never counted)
    o1..o4   01-15..01-28  no match       ZZKA -.2/.9, ZZKA 0/.1, ZZKB .1/.9, ZZKA .5/.9
    s1       01-22         "zz test sector" China .1/.5
    bulk     01-10         zqbulk title   ZZKC .1/.5, 1,100 articles
"""

import math
from datetime import datetime, timedelta, timezone

import pytest
from postgrest.exceptions import APIError

import db.supabase as db
import routers.sentiment_search as sentiment_search
import services.sentiment_service as sentiment_service
from tests.helpers import auth_header, client_for, token_for

URL_PREFIX = "test://keyword-search/"
NOW = datetime(2001, 1, 31, 12, 0, tzinfo=timezone.utc)
BULK = 1_100          # more than PostgREST's 1,000-row page
TEST_SECTOR = "Zz Test Sector"
BULK_SECTOR = "Zz Bulk Sector"

TICKERS = [
    {"ticker": "ZZKA", "name": "Zz Alpha Test", "sector": TEST_SECTOR, "status": "tracking"},
    {"ticker": "ZZKB", "name": "Zz Beta Test", "sector": TEST_SECTOR, "status": "tracking"},
    {"ticker": "ZZKC", "name": "Zz Bulk Test", "sector": BULK_SECTOR, "status": "tracking"},
    # Untracked: its tags are "other", never a ticker row or a sector member
    {"ticker": "ZZKU", "name": "Zz Untracked Test", "sector": TEST_SECTOR, "status": "untracked"},
]


def at(month_day: str, hhmm: str = "10:00", year: int = 2001) -> str:
    return f"{year}-{month_day}T{hhmm}:00+00:00"


ARTICLES = {
    "a1": (at("01-20"), "Zqvortex shakes chip makers", "Suppliers react.",
           [("ZZKA", .6, .9), ("ZZKB", -.4, .8), ("ZZKU", .5, .9),
            ("Technology", .3, .4), ("China", .2, .3)]),
    "a2": (at("01-21"), "Markets wrap", "Traders weighed the zqvortex rules.",
           [("ZZKA", .2, .2), ("ZZKB", .5, .6)]),
    "a3": (at("01-03"), "Zqvortex earlier", "First report.", [("ZZKA", .4, .7)]),
    "a4": (at("12-15", year=2000), "Zqvortex long ago", "Old news.", [("ZZKA", 1.0, .9)]),
    "a5": (at("01-20", "11:00"), "Zqvortex without tags", "Nothing tagged.", []),
    "o1": (at("01-15"), "Unrelated ZZKA news", "Nothing to see.", [("ZZKA", -.2, .9)]),
    "o2": (at("01-16"), "Another update", "Quiet day.", [("ZZKA", 0.0, .1)]),
    "o3": (at("01-17"), "Beta update", "Quiet day.", [("ZZKB", .1, .9)]),
    "o4": (at("01-28"), "Late update", "Quiet day.", [("ZZKA", .5, .9)]),
    "s1": (at("01-22"), "Zz test sector roundup", "Weekly notes.", [("China", .1, .5)]),
}


# ── Fixtures ───────────────────────────────────────────────────────────────────

def _delete_test_articles() -> None:
    """Delete every article with a test:// URL from this module, and its sentiments
    (no ON DELETE CASCADE). A crashed earlier run's leftovers are this module's
    rows too. In pages, so the id lists stay short enough for a URL."""
    client = db.get_client()
    while True:
        ids = [r["id"] for r in client.table("articles").select("id")
               .like("url", f"{URL_PREFIX}%").limit(200).execute().data]
        if not ids:
            return
        client.table("sentiments").delete().in_("article_id", ids).execute()
        client.table("articles").delete().in_("id", ids).execute()


def _insert(rows: list[tuple[str, str, str, str, list]]) -> dict[str, int]:
    """Insert (key, timestamp, title, body, tags) articles; returns key -> id."""
    client = db.get_client()
    ids: dict[str, int] = {}
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        inserted = client.table("articles").insert([
            {"timestamp": ts, "title": title, "body": body, "author": "Test",
             "source": "Test", "url": f"{URL_PREFIX}{key}"}
            for key, ts, title, body, _ in chunk
        ]).execute().data
        by_url = {r["url"]: r["id"] for r in inserted}
        ids.update({key: by_url[f"{URL_PREFIX}{key}"] for key, *_ in chunk})
        tags = [{"article_id": ids[key], "affected": a, "score": s, "confidence": c}
                for key, *_, article_tags in chunk for a, s, c in article_tags]
        if tags:
            client.table("sentiments").insert(tags).execute()
    return ids


@pytest.fixture(scope="module")
def corpus():
    """The articles above, inserted once for the module and deleted afterwards."""
    _delete_test_articles()
    try:
        rows = [(key, *spec) for key, spec in ARTICLES.items()]
        start = datetime(2001, 1, 10, tzinfo=timezone.utc)
        rows += [(f"bulk-{i}", (start + timedelta(minutes=i)).isoformat(), f"Zqbulk item {i}",
                  "Bulk body.", [("ZZKC", .1, .5)]) for i in range(BULK)]
        yield _insert(rows)
    finally:
        _delete_test_articles()


@pytest.fixture(autouse=True)
def tickers(restore_tickers):
    """The test-only tickers, for each test; restore_tickers removes them afterwards."""
    db.get_client().table("tracked_tickers").upsert([
        {**t, "sentiment_ready": True, "last_scraped": at("01-30")} for t in TICKERS
    ]).execute()


@pytest.fixture
def frozen(monkeypatch):
    """The service's clock reads NOW."""
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)
    monkeypatch.setattr(sentiment_service, "datetime", Frozen)


def window(days: int) -> tuple[datetime, datetime]:
    return sentiment_service.window_start(NOW, days), NOW


def search(q: str, days: int = 30, min_confidence: float = 0.25, mode: str = "auto"):
    return sentiment_service.search_keyword(q, days, min_confidence, mode)


def by_affected(rows: list[dict]) -> dict[str, dict]:
    return {r["affected"]: r for r in rows}


# ── search_sentiment (db layer, explicit windows) ──────────────────────────────

def test_more_than_a_page_of_matches_gives_exact_counts(corpus):
    found = db.search_sentiment("zqbulk", *window(30), 0.25, 20)

    assert found["total_matches"] == BULK
    assert by_affected(found["per_affected"])["ZZKC"] == {
        "affected": "ZZKC", "match_count": BULK, "mean_score": 0.1, "avg_conf": 0.5}
    assert sum(d["count"] for d in found["daily"]) == BULK
    assert {d["date"]: d["count"] for d in found["daily"]}["2001-01-10"] == BULK
    assert len(found["top_articles"]) == 20


def test_only_articles_in_the_window_with_tags_match(corpus):
    found = db.search_sentiment("zqvortex", *window(30), 0.25, 20)

    ids = {a["id"] for a in found["top_articles"]}
    assert ids == {corpus["a1"], corpus["a2"], corpus["a3"]}   # not a4 (too old), a5 (no tags)
    assert found["total_matches"] == 3

    longer = db.search_sentiment("zqvortex", *window(90), 0.25, 20)
    assert longer["total_matches"] == 4                         # a4 is inside 90 days


def test_window_bounds_are_inclusive(corpus):
    a1 = datetime.fromisoformat(ARTICLES["a1"][0])
    found = db.search_sentiment("zqvortex", a1, a1, 0.25, 20)
    assert [a["id"] for a in found["top_articles"]] == [corpus["a1"]]


def test_stopwords_only_match_nothing_without_an_error(corpus):
    found = db.search_sentiment("the", *window(7), 0.25, 20)
    assert found["total_matches"] == 0
    assert found["per_affected"] == found["baseline"] == found["top_articles"] == []
    assert [d["count"] for d in found["daily"]] == [0] * 7


@pytest.mark.parametrize("q", ["-zqvortex", "-zqvortex -zqbulk", "-zqvortex OR zqbulk"])
def test_a_query_of_only_exclusions_is_refused(corpus, q):
    with pytest.raises(APIError) as e:
        db.search_sentiment(q, *window(30), 0.25, 20)
    assert e.value.code == "22023"


def test_an_exclusion_with_a_word_is_fine(corpus):
    found = db.search_sentiment("zqvortex -rules", *window(30), 0.25, 20)
    assert found["total_matches"] == 2                          # a2's body says "rules"


# ── sector_sentiment (db layer) ────────────────────────────────────────────────

def test_sector_sentiment_more_than_a_page_of_rows(corpus):
    found = db.sector_sentiment(["ZZKC"], *window(30), 0.25)
    assert found["total_matches"] == BULK
    assert found["per_affected"][0]["count"] == BULK


def test_sector_sentiment_numbers(corpus):
    found = db.sector_sentiment(["ZZKA", "ZZKB"], *window(30), 0.25)

    # Any confidence, in the window: a1 a2 a3 o1 o2 o3 o4 (a4 is too old)
    assert found["total_matches"] == 7
    zzka = by_affected(found["per_affected"])["ZZKA"]
    assert zzka["count"] == 4                                   # a1 a3 o1 o4; a2 o2 below .25
    assert zzka["mean"] == pytest.approx((.6 + .4 - .2 + .5) / 4)
    # Last 7 UTC days start 01-25: o4 .5; the 7 before: a1 .6 (a2's tag is below .25)
    assert (zzka["last7_mean"], zzka["prev7_mean"]) == (pytest.approx(.5), pytest.approx(.6))


# ── Theme view (service, frozen clock) ─────────────────────────────────────────

def test_theme_numbers_match_a_hand_calculation(corpus, frozen):
    result = search("zqvortex")

    assert result.match_type == "theme"
    assert result.total_matches == 3
    rows = {r.ticker: r for r in result.tickers}
    assert list(rows) == ["ZZKA", "ZZKB"]                       # equal counts: by ticker
    # ZZKA: a1 .6, a3 .4 (a2's .2 tag is below .25); other news o1 -.2, o4 .5
    assert (rows["ZZKA"].match_count, rows["ZZKA"].mean_in_matches) == (2, 0.5)
    assert rows["ZZKA"].avg_confidence == 0.8
    assert (rows["ZZKA"].mean_in_other_news, rows["ZZKA"].other_news_count) == (0.15, 2)
    assert rows["ZZKA"].gap == 0.35
    # ZZKB: a1 -.4, a2 .5; other news o3 .1
    assert (rows["ZZKB"].match_count, rows["ZZKB"].mean_in_matches) == (2, 0.05)
    assert (rows["ZZKB"].mean_in_other_news, rows["ZZKB"].gap) == (0.1, -0.05)


def test_an_article_naming_two_tickers_counts_for_both(corpus, frozen):
    result = search("zqvortex")
    a1 = next(a for a in result.articles if a.id == str(corpus["a1"]))

    named = {s.affected for s in a1.sentiments if s.kind == "ticker"}
    assert named == {"ZZKA", "ZZKB"}
    # ...and it's left out of both tickers' "other news"
    rows = {r.ticker: r for r in result.tickers}
    assert rows["ZZKA"].other_news_count == 2 and rows["ZZKB"].other_news_count == 1


def test_untracked_tickers_and_labels_never_become_ticker_rows(corpus, frozen):
    result = search("zqvortex")

    assert "ZZKU" not in {r.ticker for r in result.tickers}
    assert [(r.name, r.kind, r.match_count, r.mean) for r in result.related] == [
        ("China", "region", 1, 0.2), ("Technology", "sector", 1, 0.3)]
    a1 = next(a for a in result.articles if a.id == str(corpus["a1"]))
    # Most confident first, ties by name
    assert [(s.affected, s.kind) for s in a1.sentiments] == [
        ("ZZKA", "ticker"), ("ZZKU", "other"), ("ZZKB", "ticker"),
        ("Technology", "sector"), ("China", "region")]


def test_total_matches_does_not_depend_on_min_confidence(corpus, frozen):
    strict = search("zqvortex", min_confidence=0.25)
    everything = search("zqvortex", min_confidence=0)

    assert strict.total_matches == everything.total_matches == 3
    assert [d.count for d in strict.daily] == [d.count for d in everything.daily]
    # ...but the numbers do: a2's .2 tag and o2's 0 count now
    zzka = {r.ticker: r for r in everything.tickers}["ZZKA"]
    assert (zzka.match_count, zzka.mean_in_matches) == (3, 0.4)
    assert (zzka.mean_in_other_news, zzka.other_news_count) == (0.1, 3)


def test_title_matches_rank_first_then_newest(corpus, frozen):
    result = search("zqvortex")

    # a1 and a3 match in the title with equal rank, so the newer comes first; a2
    # only in the body
    assert [(a.id, a.title_match) for a in result.articles] == [
        (str(corpus["a1"]), True), (str(corpus["a3"]), True), (str(corpus["a2"]), False)]


@pytest.mark.parametrize("days", [7, 30, 90])
def test_daily_has_exactly_one_bar_per_day_ending_today(corpus, frozen, days):
    result = search("zqvortex", days=days)

    assert len(result.daily) == days
    assert result.daily[-1].date == "2001-01-31"
    first = (NOW - timedelta(days=days - 1)).date().isoformat()
    assert result.daily[0].date == first
    assert sum(d.count for d in result.daily) == result.total_matches


def test_daily_counts_by_utc_day(corpus, frozen):
    counts = {d.date: d.count for d in search("zqvortex").daily if d.count}
    assert counts == {"2001-01-03": 1, "2001-01-20": 1, "2001-01-21": 1}


def test_more_than_a_page_of_matches_through_the_service(corpus, frozen):
    result = search("zqbulk")
    assert result.total_matches == BULK
    assert [(r.ticker, r.match_count) for r in result.tickers] == [("ZZKC", BULK)]


# ── Sector view vs mode=theme (service, frozen clock) ──────────────────────────

def test_an_exact_sector_name_gives_the_sector_view(corpus, frozen):
    result = search(TEST_SECTOR.lower())

    assert result.match_type == "sector"
    assert result.sector.sectors == [TEST_SECTOR] and result.sector.model_label is None
    assert result.total_matches == 7
    rows = {r.ticker: r for r in result.sector_rows}
    assert list(rows) == ["ZZKA", "ZZKB"]                       # not ZZKU: untracked
    # ZZKA: a1 .6, a3 .4, o1 -.2, o4 .5; ZZKB: a1 -.4, a2 .5, o3 .1
    assert (rows["ZZKA"].article_count, rows["ZZKA"].mean) == (4, 0.325)
    assert (rows["ZZKB"].article_count, rows["ZZKB"].mean) == (3, 0.0667)
    assert (rows["ZZKA"].vs_sector, rows["ZZKB"].vs_sector) == (0.2583, -0.2583)
    assert (rows["ZZKA"].trend_7d, rows["ZZKB"].trend_7d) == (-0.1, None)


def test_a_7_day_window_still_gets_a_14_day_trend(corpus, frozen):
    zzka = {r.ticker: r for r in search(TEST_SECTOR, days=7).sector_rows}["ZZKA"]
    assert (zzka.article_count, zzka.mean, zzka.trend_7d) == (1, 0.5, -0.1)


def test_part_of_a_sector_name_is_a_theme(corpus, frozen):
    result = search("Zz Test")
    assert result.match_type == "theme"
    assert result.total_matches == 1                            # s1's title


def test_mode_theme_searches_text_even_for_a_sector_name(corpus, frozen):
    result = search(TEST_SECTOR, mode="theme")
    assert result.match_type == "theme"
    assert result.total_matches == 1 and result.sector is None


def test_no_nan_anywhere(corpus, frozen):
    # ZZKB has no trend; the sector has no model label
    for result in (search("zqvortex"), search(TEST_SECTOR)):
        values = list(_floats(result.model_dump()))
        assert values and not any(math.isnan(v) or math.isinf(v) for v in values)


def _floats(value):
    if isinstance(value, float):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _floats(v)
    elif isinstance(value, list):
        for v in value:
            yield from _floats(v)


# ── Router (real login) ────────────────────────────────────────────────────────

def _get(**params):
    client = client_for(sentiment_search.router)
    return client.get("/api/sentiment/search", params=params,
                      headers=auth_header(token_for("viewer")))


def test_a_query_of_only_exclusions_is_a_422_with_the_reason(corpus, frozen):
    r = _get(q="-zqvortex")
    assert r.status_code == 422
    assert "only of exclusions" in r.json()["detail"]


def test_stopwords_only_is_an_empty_200(corpus, frozen):
    r = _get(q="the", days=7)
    assert r.status_code == 200
    body = r.json()
    assert (body["total_matches"], len(body["daily"]), body["articles"]) == (0, 7, [])


def test_query_is_stripped_and_defaults_apply(corpus, frozen):
    r = _get(q="  zqvortex  ")
    assert r.status_code == 200
    body = r.json()
    assert (body["query"], body["days"], body["min_confidence"]) == ("zqvortex", 30, 0.25)
    assert body["total_matches"] == 3


def test_mode_reaches_the_service(corpus, frozen):
    assert _get(q=TEST_SECTOR).json()["match_type"] == "sector"
    assert _get(q=TEST_SECTOR, mode="theme").json()["match_type"] == "theme"


@pytest.mark.parametrize("params", [
    {"q": ""},
    {"q": "   "},
    {"q": "x" * 101},
    {"q": "tariff", "days": 14},
    {"q": "tariff", "min_confidence": 1.5},
    {"q": "tariff", "mode": "sector"},
])
def test_422_for_invalid_params(params):
    assert _get(**params).status_code == 422


# ── Pure logic (no database) ───────────────────────────────────────────────────

SECTOR_LABELS = {"Technology", "Consumer", "Energy"}


@pytest.mark.parametrize("q, expected", [
    ("Technology", ["Technology"]),          # exact
    ("technology", ["Technology"]),          # case-insensitive
    ("Consumer", ["Consumer Cyclical", "Consumer Defensive"]),  # model label
    ("Tech", []),                            # part of a name is a theme
    ("Consumer C", []),
    ("health", []),
    ("Energy", []),                          # a model label with no tracked sector
    ("tariff", []),
])
def test_match_sectors_is_exact(q, expected):
    tracked = {"Technology", "Consumer Cyclical", "Consumer Defensive", "Basic Materials"}
    assert sentiment_service._match_sectors(q, tracked, SECTOR_LABELS) == expected


def test_sector_map_targets_real_model_labels():
    # The real labels, from core.sentiment (imports torch but loads no model)
    sector_labels, region_labels = sentiment_service._model_labels()
    assert set(sentiment_service.YF_SECTOR_TO_MODEL.values()) <= sector_labels
    assert "China" in region_labels and not sector_labels & region_labels


@pytest.mark.parametrize("end, days, start", [
    ("2026-12-14T15:30:00+00:00", 7, "2026-12-08T00:00:00+00:00"),
    ("2026-12-14T15:30:00+00:00", 1, "2026-12-14T00:00:00+00:00"),
    ("2026-12-14T00:00:00+00:00", 30, "2026-11-15T00:00:00+00:00"),
    ("2026-03-01T10:00:00+00:00", 2, "2026-02-28T00:00:00+00:00"),
    # 00:30 in UTC+1 is still the 13th in UTC
    ("2026-12-14T00:30:00+01:00", 7, "2026-12-07T00:00:00+00:00"),
])
def test_window_start_is_midnight_utc_days_minus_one_before(end, days, start):
    result = sentiment_service.window_start(datetime.fromisoformat(end), days)
    assert result == datetime.fromisoformat(start)
    assert result.tzinfo == timezone.utc


def test_oldest_scrape_is_the_oldest_ready_ticker():
    rows = [
        {"sentiment_ready": True, "last_scraped": "2026-12-06T12:58:54.74836+00:00"},
        {"sentiment_ready": True, "last_scraped": "2026-11-29T01:03:08Z"},
        {"sentiment_ready": False, "last_scraped": "2026-01-01T00:00:00Z"},   # first scrape
        {"sentiment_ready": True, "last_scraped": None},
    ]
    assert sentiment_service.oldest_scrape(rows) == datetime(2026, 11, 29, 1, 3, 8,
                                                             tzinfo=timezone.utc)


def test_oldest_scrape_is_none_without_a_ready_scraped_ticker():
    assert sentiment_service.oldest_scrape([]) is None
    assert sentiment_service.oldest_scrape(
        [{"sentiment_ready": False, "last_scraped": "2026-01-01T00:00:00Z"},
         {"sentiment_ready": True, "last_scraped": None}]) is None


@pytest.mark.parametrize("value, expected", [
    (-0.05495, -0.055),          # half-way on the decimal value, not its binary one
    (0.13495, 0.135),
    (-0.11315, -0.1132),         # half to even
    (-0.29445, -0.2944),
    (0.3333333, 0.3333),
    (None, None),
    (float("nan"), None),
])
def test_rounding(value, expected):
    assert sentiment_service._r(value) == expected
