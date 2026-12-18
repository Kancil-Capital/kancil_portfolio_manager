"""
scripts/check_financials.py
Data-quality check for the Excel export: pulls annual statements from yfinance for real
tickers and reports which template rows came back, which needed a fallback, and which are
missing.

Run from the backend/ directory:
    uv run python scripts/check_financials.py                 # all tracked tickers
    uv run python scripts/check_financials.py LLY HSBA.L ASML # chosen tickers
    uv run python scripts/check_financials.py --record LLY    # also save raw yfinance data to
                                                              # tests/fixtures/<ticker>.json
"""

import argparse
import json
import sys
import time
from pathlib import Path

# Ensure backend/ is on sys.path when running as a script
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.row_map import ROW_MAP  # noqa: E402
from db.financials_models import Financials  # noqa: E402
from services import financials_service as fs  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
PAUSE_SECONDS = 1.0  # be polite to Yahoo


def row_status(fin: Financials, key: str) -> str:
    """ok | fallback | zero | partial | n/a | MISSING for one row across its years."""
    values = fin.rows[key]
    kinds = {n.kind for n in fin.notes if n.field == key}
    if all(v is None for v in values):
        return "n/a" if "not_applicable" in kinds else "MISSING"
    if any(v is None for v in values):
        return "partial"
    if "assumed_zero" in kinds:
        return "zero"
    if "fallback" in kinds:
        return "fallback"
    return "ok"


def tracked_tickers() -> list[str]:
    import db.supabase as db

    return sorted(r["ticker"] for r in db.get_all_tracked_tickers())


def report(ticker: str, fin: Financials) -> dict[str, str]:
    c = fin.company
    print(f"\n{ticker}  {c.name}")
    print(f"  sector: {c.sector} / {c.industry}"
          + (f"   MODEL FIT: {fin.model_fit}" if fin.model_fit else ""))
    print(f"  years: {', '.join(y.label for y in fin.years)}")
    print(f"  price {c.price} {c.price_currency}, statements in {c.reporting_currency}, "
          f"shares {c.shares_outstanding}, last FYE {c.last_fiscal_year_end}")
    statuses = {spec.key: row_status(fin, spec.key) for spec in ROW_MAP}
    for spec in ROW_MAP:
        if statuses[spec.key] != "ok":
            print(f"  {statuses[spec.key]:<9} {spec.sheet} {spec.cells}  {spec.capiq_label}")
    for n in fin.notes:
        if n.field in ("price", "currency", "years"):
            print(f"  note: {n.field}: {n.detail}")
    return statuses


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tickers", nargs="*", help="default: all tracked tickers")
    parser.add_argument("--record", action="store_true", help="save raw data as test fixtures")
    args = parser.parse_args()

    tickers = [t.upper() for t in args.tickers]
    if not tickers:
        try:
            tickers = tracked_tickers()
        except Exception as e:
            print(f"Could not read tracked tickers ({e}). Pass tickers as arguments.")
            return 2

    results: dict[str, dict[str, str] | str] = {}
    for i, ticker in enumerate(tickers):
        if i:
            time.sleep(PAUSE_SECONDS)
        try:
            raw = fs.fetch_raw(ticker)
            if args.record:
                FIXTURES.mkdir(parents=True, exist_ok=True)
                (FIXTURES / f"{ticker}.json").write_text(json.dumps(raw.to_dict(), indent=1))
            fin = fs.build_financials(ticker, raw, fetched_at=fs._utcnow())
            results[ticker] = report(ticker, fin)
        except fs.FinancialsUnavailable as e:
            print(f"\n{ticker}  UNAVAILABLE: {e}")
            results[ticker] = str(e)

    # Markdown summary to paste into the PR description
    print("\n| Ticker | ok | fallback/zero | partial | missing | n/a |")
    print("| :- | -: | -: | -: | -: | -: |")
    for ticker, res in results.items():
        if isinstance(res, str):
            print(f"| {ticker} | unavailable: {res} | | | | |")
            continue
        vals = list(res.values())
        print(f"| {ticker} | {vals.count('ok')} | {vals.count('fallback') + vals.count('zero')} "
              f"| {vals.count('partial')} | {vals.count('MISSING')} | {vals.count('n/a')} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
