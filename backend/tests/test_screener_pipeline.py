"""
Screener pipeline: every filter runs on every company, hard fails exclude, soft ones
flag, and pathways are AND within / OR across. The DB and prices are faked.
"""

import threading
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
    income = [{"Total Revenue": 4e9, "Gross Profit": 2e9, "Operating Income": 1.2e9,
               "EBITDA": 1.5e9, "Net Income": 8e8, "Interest Expense": 1e8,
               "Tax Rate For Calcs": 0.25}] * periods
    balance = [{"Stockholders Equity": 3e9, "Total Debt": 1e9, "Cash And Cash Equivalents": 5e8}]
    cash = [{"Free Cash Flow": f} for f in fcf]
    statements = {k: dict(zip(YEARS, v)) for k, v in
                  (("income", income), ("balance", balance), ("cashflow", cash))}
    snap = {"ticker": ticker, "statements": statements,
            "info": {"sharesOutstanding": 1e8, "forwardEps": cap / 1e8 / 20,
                     "forwardRevenueGrowth": 0.05},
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


def test_unknown_hard_pathway_condition_blocks_under_exclude():
    r = screen(company("NOSNAP", snapshot=False))["NOSNAP"]
    quality = next(p for p in r.pathways if p.id == "quality")
    roic = next(x for x in quality.results if x.metric == "roic")
    assert roic.outcome == "UNKNOWN" and roic.reason == "ROIC unknown: statements not scraped yet"
    assert quality.status == "not_member" and not r.shortlisted


def test_disabled_filters_and_pathways_are_evaluated_but_never_act():
    raw = CONFIG.model_dump()
    raw["eligibility"][0]["enabled"] = False  # market cap off: the small company is investable
    raw["pathways"][0]["enabled"] = False  # quality off
    r = pipeline.screen_company(pipeline.ScreenerConfig.model_validate(raw),
                                company("SMALL", cap=5e8))
    cap = r.stage1[0]
    assert (cap.outcome, cap.effect, cap.enabled) == ("FAIL", "none", False)
    assert r.stage1_status == "pass"
    assert {p.id: p.status for p in r.pathways}["quality"] == "off"


@pytest.mark.parametrize("results, status", [
    ([("hard", "PASS", "none"), ("soft", "FAIL", "flag")], "member"),
    ([("hard", "PASS", "none"), ("hard", "FAIL", "exclude")], "not_member"),
    ([("hard", "PASS", "none"), ("hard", "UNKNOWN", "flag")], "member"),  # qualifies, flagged
    ([("hard", "UNKNOWN", "exclude")], "not_member"),
    ([("soft", "PASS", "none")], "not_member"),  # no hard condition: shortlists nobody
])
def test_pathway_status(results, status):
    rs = [pipeline.FilterResult(filter_id="x", metric="m", label="M", value=None, op=">=",
                                threshold=1, mode=m, outcome=o, effect=e, reason="")
          for m, o, e in results]
    assert pipeline.pathway_status(rs) == status
    assert pipeline.pathway_status(rs, enabled=False) == "off"


def test_missing_reason_distinguishes_short_history():
    reason, three = pipeline.missing_reason, company("T", periods=3)
    assert reason("revenue_cagr_3y", three) == "needs 4 annual reports, has 3"
    assert reason("fcf_growth", company("T", periods=1)) == "needs 2 annual reports, has 1"
    assert reason("fcf_growth", three) == "missing from Yahoo's data"  # two would do
    assert reason("market_cap_usd", company("T", snapshot=False)) == "missing from Yahoo's data"


def test_missing_reason_for_a_debt_free_company():
    c = company("T")
    assert pipeline.missing_reason("interest_cover", c) == "missing from Yahoo's data"
    c.snapshot["statements"]["income"][YEARS[0]] = {"EBIT": 1.0}
    c.snapshot["statements"]["balance"][YEARS[0]] = {"Total Debt": 0.0}
    assert pipeline.missing_reason("interest_cover", c) == "no interest to cover"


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
    companies, scraped = pipeline.load_companies(CONFIG.cycle)
    assert companies[0].snapshot is c.snapshot and scraped == "2026-12-01T00:00:00+00:00"

    pipeline.invalidate_cache()
    first = pipeline.get_results(CONFIG)
    assert pipeline.get_results(CONFIG) is first

    edited = CONFIG.model_copy(update={"pathways": CONFIG.pathways[:1]})
    loads = []
    monkeypatch.setattr(pipeline, "load_companies", lambda cycle: loads.append(cycle) or ([], None))
    assert pipeline.get_results(edited) is not first and loads == []  # data reused, new run

    pipeline.invalidate_cache()
    assert pipeline.get_results(CONFIG) is not first and loads == [CONFIG.cycle]


def test_every_registered_metric_is_reported_even_if_no_filter_uses_it():
    r = screen(company("A"))["A"]
    assert "momentum_12_1" in r.metrics and set(r.metrics) == set(pipeline.REGISTRY)


def test_a_cold_load_does_not_block_a_cached_cycle_and_loads_once(monkeypatch):
    pipeline.invalidate_cache()
    gate, loads = threading.Event(), []

    def load(cycle):
        loads.append(cycle)
        if cycle == "slow":
            gate.wait(5)
        return [company("A")], None
    monkeypatch.setattr(pipeline, "load_companies", load)
    pipeline.get_results(CONFIG)  # warm the shipped cycle

    slow = CONFIG.model_copy(update={"cycle": "slow"})
    threads = [threading.Thread(target=pipeline.get_results, args=(slow,)) for _ in range(2)]
    for t in threads:
        t.start()
    done = threading.Event()
    threading.Thread(target=lambda: (pipeline.get_results(CONFIG), done.set())).start()
    assert done.wait(2)  # served from cache while "slow" is still loading
    gate.set()
    for t in threads:
        t.join(5)
    assert loads == [CONFIG.cycle, "slow"]  # two requests for "slow", one load
    pipeline.invalidate_cache()
