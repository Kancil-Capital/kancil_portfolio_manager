"""
screener/pipeline.py
Runs a screen: every enabled filter on every company (also those already excluded,
so counts don't depend on filter order). Eligible = no stage 1-2 "exclude"; a
pathway member passes all its hard conditions (AND); shortlisted = eligible and a
member of any pathway (OR). Results are cached in memory per config.
"""

import threading
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel

import db.supabase as db
from screener import prices
from screener.config import Filter, ScreenerConfig
from screener.engine import FilterResult, evaluate
from screener.metrics import REGISTRY, CompanyData, compute_all

CACHE_TTL = timedelta(hours=6)
# Annual reports a metric needs; with enough of them, a gap is Yahoo's, not short history
MIN_REPORTS = {"revenue_cagr_3y": 4, "eps_growth": 2, "operating_margin_change": 2, "fcf_growth": 2,
               "rule_of_40": 2}


class PathwayResult(BaseModel):
    id: str
    label: str
    status: Literal["member", "not_member", "off"]
    results: list[FilterResult]


class CompanyResult(BaseModel):
    ticker: str
    name: str
    exchange: str | None
    region: str
    industry: str | None
    metrics: dict[str, float | None]
    stage1: list[FilterResult]
    stage2: list[FilterResult]
    stage1_status: Literal["pass", "excluded"]
    stage2_status: Literal["pass", "flagged", "excluded"]
    eligible: bool
    pathways: list[PathwayResult]
    shortlisted: bool


class FunnelStep(BaseModel):
    label: str
    count: int


class ScreenerRun(BaseModel):
    cycle: str
    theme: str
    sectors: list[str]
    regions: list[str]
    scraped_at: str | None  # newest snapshot in the cycle
    generated_at: str
    funnel: list[FunnelStep]
    companies: list[CompanyResult]


def missing_reason(metric: str, data: CompanyData) -> str:
    if data.snapshot is None and REGISTRY[metric].factor != "eligibility":
        return "statements not scraped yet"
    periods = (data.snapshot or {}).get("reporting_periods") or 0
    if periods < (needed := MIN_REPORTS.get(metric, 0)):
        return f"needs {needed} annual reports, has {periods}"
    interest, debt = data.line("income", "Interest Expense"), data.line("balance", "Total Debt")
    if metric == "interest_cover" and (interest == 0 or (interest is None and debt == 0)):
        return "no interest to cover"
    return "missing from Yahoo's data"


def _evaluate(f: Filter, data: CompanyData, values: dict, filter_id: str) -> FilterResult:
    m = REGISTRY[f.metric]
    r = evaluate(f, values[f.metric], data.row["region"], label=m.label, unit=m.unit,
                 filter_id=filter_id, missing_reason=missing_reason(f.metric, data))
    return r if f.enabled else r.model_copy(update={"enabled": False, "effect": "none"})


def pathway_status(results: list[FilterResult], enabled: bool = True) -> str:
    """Member if it has an enabled hard condition and none of them blocks. A hard
    UNKNOWN blocks only when its missing rule is exclude; with flag it qualifies, flagged."""
    hard = [r for r in results if r.mode == "hard" and r.enabled]
    if not enabled:
        return "off"
    return "member" if hard and all(r.effect != "exclude" for r in hard) else "not_member"


def screen_company(config: ScreenerConfig, data: CompanyData,
                   values: dict[str, float | None] | None = None) -> CompanyResult:
    # Every metric, not only the ones filters use: the page shows them all
    values = values if values is not None else compute_all(data)
    stages = {1: [], 2: []}
    for f in config.eligibility:
        stages[f.stage].append(_evaluate(f, data, values, f.id))
    pathways = []
    for p in config.pathways:
        results = [_evaluate(c, data, values, f"{p.id}.{c.id}") for c in p.conditions]
        pathways.append(PathwayResult(id=p.id, label=p.label, results=results,
                                      status=pathway_status(results, p.enabled)))

    def effects(stage: int) -> set[str]:
        return {r.effect for r in stages[stage]}
    eligible = "exclude" not in effects(1) | effects(2)
    row = data.row
    return CompanyResult(
        ticker=row["ticker"], name=row.get("name") or row["ticker"], exchange=row.get("exchange"),
        region=row["region"], industry=row.get("industry") or data.info.get("industry"),
        metrics=values, stage1=stages[1], stage2=stages[2],
        stage1_status="excluded" if "exclude" in effects(1) else "pass",
        stage2_status="excluded" if "exclude" in effects(2) else
        "flagged" if "flag" in effects(2) else "pass",
        eligible=eligible, pathways=pathways,
        shortlisted=eligible and any(p.status == "member" for p in pathways),
    )


def run_screen(config: ScreenerConfig, companies: list[CompanyData],
               scraped_at: str | None = None,
               values: list[dict[str, float | None]] | None = None) -> ScreenerRun:
    """values: metrics already computed per company (they don't depend on the config)."""
    results = [screen_company(config, c, values[i] if values else None)
               for i, c in enumerate(companies)]
    after1 = [r for r in results if r.stage1_status == "pass"]
    funnel = [
        FunnelStep(label="Active universe", count=len(results)),
        FunnelStep(label="Investable", count=len(after1)),
        FunnelStep(label="Enough history", count=sum(r.eligible for r in after1)),
        FunnelStep(label="Shortlisted", count=sum(r.shortlisted for r in results)),
    ]
    return ScreenerRun(
        cycle=config.cycle, theme=config.theme.name, sectors=config.theme.sectors,
        regions=config.universe.regions, scraped_at=scraped_at,
        generated_at=datetime.now(timezone.utc).isoformat(), funnel=funnel, companies=results,
    )


def load_companies(cycle: str) -> tuple[list[CompanyData], str | None]:
    """Everything the metrics need, from the DB and the price cache."""
    rows = db.get_screener_universe(cycle)
    snapshots = {s["ticker"]: s for s in db.get_screener_snapshots(cycle)}
    series = prices.get_series_many([r["ticker"] for r in rows])
    currencies = {r.get("currency") for r in rows} | {r.get("financial_currency") for r in rows} \
        | {s["info"].get("financialCurrency") for s in snapshots.values()}
    rates = prices.fx_rates({c for c in currencies if c})
    companies = [CompanyData(row=r, snapshot=snapshots.get(r["ticker"]),
                             prices=series.get(r["ticker"], []), rates=rates) for r in rows]
    scraped = max((s["scraped_at"] for s in snapshots.values()), default=None)
    return companies, scraped


MAX_CACHED_RUNS = 64  # edits on the page produce many configs; keep the recent ones
# cycle -> (loaded at, companies, their metric values, newest scrape)
_companies: dict[str, tuple[datetime, list[CompanyData], list[dict], str | None]] = {}
_runs: OrderedDict[str, ScreenerRun] = OrderedDict()
_cache_lock = threading.Lock()  # guards the two dicts above; never held while loading
_load_locks: dict[str, threading.Lock] = {}  # one per cycle: a single request loads it


def _cached(cycle: str):
    hit = _companies.get(cycle)
    return hit if hit and datetime.now(timezone.utc) - hit[0] < CACHE_TTL else None


def _companies_for(cycle: str) -> tuple[datetime, list[CompanyData], list[dict], str | None]:
    """The cycle's data (DB, prices, FX) and metrics, loaded once per CACHE_TTL and
    shared by all runs: editing a threshold only re-evaluates filters. A cold load
    (seconds: Yahoo downloads) holds only its cycle's load lock, so requests for
    data already cached never wait behind it."""
    with _cache_lock:
        if hit := _cached(cycle):
            return hit
        load_lock = _load_locks.setdefault(cycle, threading.Lock())
    with load_lock:
        with _cache_lock:
            if hit := _cached(cycle):  # another request loaded it while we waited
                return hit
        companies, scraped_at = load_companies(cycle)
        loaded = (datetime.now(timezone.utc), companies, [compute_all(c) for c in companies],
                  scraped_at)
        with _cache_lock:
            _companies[cycle] = loaded
            _runs.clear()  # runs computed from older data are stale
        return loaded


def get_results(config: ScreenerConfig) -> ScreenerRun:
    """The screen for any config (the YAML one or an edit from the page)."""
    key = config.model_dump_json()
    loaded_at, companies, values, scraped_at = _companies_for(config.cycle)
    with _cache_lock:
        if key in _runs:
            _runs.move_to_end(key)
            return _runs[key]
    run = run_screen(config, companies, scraped_at, values)
    with _cache_lock:
        hit = _companies.get(config.cycle)
        if hit and hit[0] == loaded_at:  # don't cache a run from data replaced meanwhile
            _runs[key] = run
            if len(_runs) > MAX_CACHED_RUNS:
                _runs.popitem(last=False)
    return run


def invalidate_cache() -> None:
    with _cache_lock:
        _companies.clear()
        _runs.clear()
