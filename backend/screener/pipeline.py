"""
screener/pipeline.py
Runs a screen: every enabled filter on every company (also those already excluded,
so counts don't depend on filter order). Eligible = no stage 1-2 "exclude"; a
pathway member passes all its hard conditions (AND); shortlisted = eligible and a
member of any pathway (OR). Results are cached in memory per config.
"""

import threading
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
MIN_REPORTS = {"revenue_cagr_3y": 4, "eps_growth": 2, "operating_margin_change": 2, "fcf_growth": 2}


class PathwayResult(BaseModel):
    id: str
    label: str
    status: Literal["member", "not_member", "undetermined"]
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
    return "missing from Yahoo's data"


def _evaluate(f: Filter, data: CompanyData, values: dict, filter_id: str) -> FilterResult:
    m = REGISTRY[f.metric]
    return evaluate(f, values[f.metric], data.row["region"], label=m.label, unit=m.unit,
                    filter_id=filter_id, missing_reason=missing_reason(f.metric, data))


def pathway_status(results: list[FilterResult]) -> str:
    hard = [r for r in results if r.mode == "hard"]
    if any(r.outcome == "FAIL" or r.effect == "exclude" for r in hard):
        return "not_member"
    return "undetermined" if any(r.effect == "flag" for r in hard) else "member"


def screen_company(config: ScreenerConfig, data: CompanyData) -> CompanyResult:
    values = compute_all(data, config.metric_keys())
    stages = {1: [], 2: []}
    for f in config.eligibility:
        if f.enabled:
            stages[f.stage].append(_evaluate(f, data, values, f.id))
    pathways = []
    for p in config.pathways:
        if p.enabled:
            results = [_evaluate(c, data, values, f"{p.id}.{c.id}") for c in p.conditions
                       if c.enabled]
            pathways.append(PathwayResult(id=p.id, label=p.label, results=results,
                                          status=pathway_status(results)))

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
               scraped_at: str | None = None) -> ScreenerRun:
    results = [screen_company(config, c) for c in companies]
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


_cache: dict[str, tuple[datetime, ScreenerRun]] = {}
_cache_lock = threading.Lock()


def get_results(config: ScreenerConfig) -> ScreenerRun:
    """The screen for this config, from the cache when fresh. One run at a time."""
    key = config.model_dump_json()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and datetime.now(timezone.utc) - cached[0] < CACHE_TTL:
            return cached[1]
        companies, scraped_at = load_companies(config.cycle)
        run = run_screen(config, companies, scraped_at)
        _cache[key] = (datetime.now(timezone.utc), run)
        return run


def invalidate_cache() -> None:
    with _cache_lock:
        _cache.clear()
