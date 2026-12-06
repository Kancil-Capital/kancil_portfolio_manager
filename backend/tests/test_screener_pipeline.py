"""
Screener pipeline: every filter runs on every company, hard stage 1 fails exclude,
soft stage 2 fails only flag, pathways are AND within / OR across with only hard
conditions deciding, and the funnel counts follow. The DB and prices are faked.
"""

from datetime import date

import pytest

from screener import pipeline
from screener.config_loader import load_config
from screener.metrics import CompanyData

CONFIG = load_config()
YEARS = ["2025-12-31", "2024-12-31", "2023-12-31", "2022-12-31"]


def company(ticker, cap=5e9, adv=5e7, listed="2000-01-01", periods=4, fcf=(1.2e9, 1.0e9),
            snapshot=True):
    """A USD company priced so that market cap = cap. Default: quality and value member."""
    income = [{"Total Revenue": 4e9, "Operating Income": 1.2e9, "EBITDA": 1.5e9,
               "Net Income": 8e8, "Interest Expense": 1e8, "Tax Rate For Calcs": 0.25}] * periods
    balance = [{"Stockholders Equity": 3e9, "Total Debt": 1e9, "Cash And Cash Equivalents": 5e8}]
    cash = [{"Free Cash Flow": f} for f in fcf]
    statements = {k: dict(zip(YEARS, v)) for k, v in
                  (("income", income), ("balance", balance), ("cashflow", cash))}
    snap = {"ticker": ticker, "info": {"sharesOutstanding": 1e8}, "statements": statements,
            "reporting_periods": periods, "scraped_at": "2026-12-01T00:00:00+00:00"}
    row = {"ticker": ticker, "name": ticker, "region": "us", "currency": "USD", "price": cap / 1e8,
           "financial_currency": "USD", "avg_volume_3m": adv / (cap / 1e8),
           "first_trade_date": listed, "listing_status": "active"}
    return CompanyData(row=row, snapshot=snap if snapshot else None, prices=[],
                       rates={"USD": 1.0}, today=date(2026, 12, 6))


def screen(*companies):
    return {c.ticker: c for c in pipeline.run_screen(CONFIG, list(companies)).companies}


def test_strong_company_is_eligible_and_shortlisted():
    r = screen(company("GOOD"))["GOOD"]
    assert r.stage1_status == "pass" and r.stage2_status == "pass" and r.eligible
    status = {p.id: p.status for p in r.pathways}
    assert status["quality"] == "member" and status["value"] == "member"
    assert status["growth"] == "not_member"  # flat revenue
    assert r.shortlisted


def test_hard_stage_1_fail_excludes_but_everything_is_still_evaluated():
    r = screen(company("SMALL", cap=5e8))["SMALL"]
    assert r.stage1_status == "excluded" and not r.eligible and not r.shortlisted
    assert all(p.results for p in r.pathways)  # pathways still evaluated
    assert {p.id: p.status for p in r.pathways}["quality"] == "member"


def test_soft_stage_2_fail_flags_but_stays_eligible():
    r = screen(company("NEW", listed="2026-03-01"))["NEW"]
    assert r.stage2_status == "flagged" and r.eligible and r.shortlisted


def test_unknown_hard_pathway_condition_is_undetermined_not_failed():
    c = company("NOSNAP", snapshot=False)
    r = screen(c)["NOSNAP"]
    quality = next(p for p in r.pathways if p.id == "quality")
    assert quality.status == "undetermined"
    roic = next(x for x in quality.results if x.metric == "roic")
    assert roic.outcome == "UNKNOWN" and roic.reason == "ROIC unknown: statements not scraped yet"
    assert not r.shortlisted


@pytest.mark.parametrize("results, status", [
    ([("hard", "PASS", "none"), ("soft", "FAIL", "flag")], "member"),
    ([("hard", "PASS", "none"), ("hard", "FAIL", "exclude")], "not_member"),
    ([("hard", "PASS", "none"), ("hard", "UNKNOWN", "flag")], "undetermined"),
    ([("hard", "UNKNOWN", "exclude")], "not_member"),
    ([("hard", "UNKNOWN", "none")], "member"),  # missing: ignore
])
def test_pathway_status(results, status):
    rs = [pipeline.FilterResult(filter_id="x", metric="m", label="M", value=None, op=">=",
                                threshold=1, mode=m, outcome=o, effect=e, reason="")
          for m, o, e in results]
    assert pipeline.pathway_status(rs) == status


def test_missing_reason_distinguishes_short_history():
    assert pipeline.missing_reason("revenue_cagr_3y", company("T", periods=2)) == \
        "needs more history (only 2 annual reports)"
    assert pipeline.missing_reason("roic", company("T")) == "missing from Yahoo's data"
    assert pipeline.missing_reason("market_cap_usd", company("T", snapshot=False)) == \
        "missing from Yahoo's data"


def test_funnel_counts():
    run = pipeline.run_screen(CONFIG, [company("A"), company("B", cap=5e8),
                                       company("C", fcf=(-1e9, 1e9), cap=5e10)])
    assert [(s.label, s.count) for s in run.funnel] == [
        ("Active universe", 3), ("Investable", 2), ("Enough history", 2), ("Shortlisted", 2)]


def test_load_companies_and_result_cache(monkeypatch):
    c = company("XOM")
    monkeypatch.setattr(pipeline.db, "get_screener_universe", lambda cycle: [c.row])
    monkeypatch.setattr(pipeline.db, "get_screener_snapshots", lambda cycle: [c.snapshot])
    monkeypatch.setattr(pipeline.prices, "get_series_many", lambda t: {})
    monkeypatch.setattr(pipeline.prices, "fx_rates", lambda currencies: {"USD": 1.0})
    companies, scraped = pipeline.load_companies("2026-C1")
    assert companies[0].snapshot is c.snapshot and scraped == "2026-12-01T00:00:00+00:00"

    pipeline.invalidate_cache()
    first = pipeline.get_results(CONFIG)
    assert pipeline.get_results(CONFIG) is first
    pipeline.invalidate_cache()
    assert pipeline.get_results(CONFIG) is not first
