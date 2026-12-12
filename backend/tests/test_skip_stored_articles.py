"""
The FinBERT consumer skips articles it would throw away: URLs already seen in this
run, and URLs already stored. If the stored-URL lookup fails it scores everything.
The DB and get_sentiment_batch are faked.
"""

import logging
import queue
from datetime import datetime, timezone

import pytest

import db.supabase as supabase_db
import workers.sentiment_pipeline as pipeline
from workers.scrapers.base import Article


def article(url: str) -> Article:
    return Article(
        title=f"Title {url}", body="Body", url=url, author="A", source="CNBC",
        timestamp=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


def run_consumer(urls: list[str], batch_size: int = 10, event_queue=None) -> int:
    q: queue.Queue = queue.Queue()
    for u in urls:
        q.put(article(u))
    q.put(None)
    return pipeline._run_finbert_consumer(q, event_queue, batch_size=batch_size)


@pytest.fixture
def world(monkeypatch):
    """Fake DB + FinBERT. `stored` is the set of URLs already in articles."""
    state = {
        "stored": set(),
        "scored_titles": [],  # every title sent to get_sentiment_batch, in order
        "batch_calls": 0,
        "lookups": [],        # URL lists passed to get_existing_urls
        "upserted": [],
        "sentiments": [],
    }

    def fake_batch(batch):
        state["batch_calls"] += 1
        state["scored_titles"].extend(a["title"] for a in batch)
        return [[("NVDA", 0.5, 0.9)] for _ in batch]

    def fake_existing(urls):
        state["lookups"].append(list(urls))
        return {u for u in urls if u in state["stored"]}

    def fake_upsert(rows):
        state["upserted"].extend(rows)
        new = [r for r in rows if r["url"] not in state["stored"]]
        return [{"id": i, "url": r["url"]} for i, r in enumerate(new)]

    monkeypatch.setattr(pipeline, "get_sentiment_batch", fake_batch)
    monkeypatch.setattr(pipeline.db, "get_existing_urls", fake_existing)
    monkeypatch.setattr(pipeline.db, "upsert_articles", fake_upsert)
    monkeypatch.setattr(pipeline.db, "insert_sentiments", state["sentiments"].extend)
    return state


def test_duplicate_url_in_run_is_scored_once(world):
    done = run_consumer(["u/1", "u/2", "u/1", "u/1"], batch_size=2)

    assert world["scored_titles"] == ["Title u/1", "Title u/2"]
    assert done == 2
    assert [r["url"] for r in world["upserted"]] == ["u/1", "u/2"]
    # The second batch is all in-run duplicates, so it never reaches the DB lookup
    assert world["lookups"] == [["u/1", "u/2"]]


def test_stored_url_is_not_scored(world):
    world["stored"] = {"u/old"}

    done = run_consumer(["u/old", "u/new"])

    assert world["scored_titles"] == ["Title u/new"]
    assert done == 1
    assert [r["url"] for r in world["upserted"]] == ["u/new"]
    assert {s["article_id"] for s in world["sentiments"]} == {0}


def test_batch_of_only_stored_urls_skips_finbert(world):
    world["stored"] = {"u/1", "u/2"}

    done = run_consumer(["u/1", "u/2"])

    assert world["batch_calls"] == 0
    assert done == 0
    assert world["upserted"] == []


def test_lookup_failure_scores_the_whole_batch(world, monkeypatch, caplog):
    world["stored"] = {"u/1"}

    def boom(urls):
        raise RuntimeError("supabase down")

    monkeypatch.setattr(pipeline.db, "get_existing_urls", boom)

    with caplog.at_level(logging.WARNING, logger=pipeline.log.name):
        done = run_consumer(["u/1", "u/2", "u/2"])

    # Fail open: everything new to this run is scored; the upsert still dedupes
    assert world["scored_titles"] == ["Title u/1", "Title u/2"]
    assert done == 2
    assert [r["url"] for r in world["upserted"]] == ["u/1", "u/2"]
    assert "Stored-URL lookup failed" in caplog.text


def test_finbert_errors_propagate_and_summary_is_still_logged(world, monkeypatch, caplog):
    def boom(batch):
        raise RuntimeError("model crashed")

    monkeypatch.setattr(pipeline, "get_sentiment_batch", boom)

    with caplog.at_level(logging.INFO, logger=pipeline.log.name):
        with pytest.raises(RuntimeError, match="model crashed"):
            run_consumer(["u/1"])

    assert "Consumer: scraped 1" in caplog.text
    assert world["upserted"] == []


def test_summary_counts(world, caplog):
    world["stored"] = {"u/old"}

    with caplog.at_level(logging.INFO, logger=pipeline.log.name):
        run_consumer(["u/old", "u/new", "u/new", "u/other"], batch_size=2)

    assert (
        "Consumer: scraped 4, skipped-in-run 1, skipped-already-stored 1, scored 2"
        in caplog.text
    )


def test_stream_events_count_scored_articles(world):
    world["stored"] = {"u/old"}
    events: queue.Queue = queue.Queue()

    run_consumer(["u/old", "u/new"], event_queue=events)

    stages = []
    while not events.empty():
        stages.append(events.get())
    assert [e.stage for e in stages] == ["analyzing", "done"]
    assert stages[-1].articles_done == 1


# ── get_existing_urls ─────────────────────────────────────────────────────────

class FakeClient:
    """Records the URL list of each in_("url", ...) request; `stored` are the
    URLs the fake articles table holds."""

    def __init__(self, stored: set[str]):
        self.stored = stored
        self.requests: list[list[str]] = []

    def table(self, name):
        assert name == "articles"
        return self

    def select(self, columns):
        assert columns == "url"
        return self

    def in_(self, column, values):
        assert column == "url"
        self._values = list(values)
        self.requests.append(self._values)
        return self

    def execute(self):
        class Result:
            data = [{"url": u} for u in self._values if u in self.stored]
        return Result()


def test_get_existing_urls_queries_in_chunks(monkeypatch):
    urls = [f"https://example.com/{i}" for i in range(250)]
    client = FakeClient(stored={urls[0], urls[150], urls[249]})
    monkeypatch.setattr(supabase_db, "get_client", lambda: client)

    found = supabase_db.get_existing_urls(urls)

    assert [len(r) for r in client.requests] == [100, 100, 50]
    assert [u for r in client.requests for u in r] == urls
    assert found == {urls[0], urls[150], urls[249]}


def test_get_existing_urls_dedupes_and_skips_empty_input(monkeypatch):
    client = FakeClient(stored=set())
    monkeypatch.setattr(supabase_db, "get_client", lambda: client)

    assert supabase_db.get_existing_urls([]) == set()
    assert client.requests == []

    supabase_db.get_existing_urls(["a", "b", "a"])
    assert client.requests == [["a", "b"]]


def test_get_existing_urls_raises_on_error(monkeypatch):
    client = FakeClient(stored=set())

    def broken_execute():
        raise RuntimeError("timeout")

    client.execute = broken_execute
    monkeypatch.setattr(supabase_db, "get_client", lambda: client)

    with pytest.raises(RuntimeError):
        supabase_db.get_existing_urls(["a"])
