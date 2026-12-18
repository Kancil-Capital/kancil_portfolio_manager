"""
screener/engine.py
The one generic evaluator. A filter + a metric value -> FilterResult.

outcome is what the data says: PASS, FAIL, UNKNOWN (value missing), or INFO (a
descriptive filter with no threshold). effect is what that does to the company:
  hard FAIL -> exclude      soft FAIL -> flag      desc -> none
  UNKNOWN   -> the filter's missing rule (exclude, flag or ignore -> none)
UNKNOWN is never silently a FAIL: it keeps its own outcome and reason.
"""

from typing import Literal

from pydantic import BaseModel

from screener.config import Filter, Threshold

Outcome = Literal["PASS", "FAIL", "UNKNOWN", "INFO"]
Effect = Literal["exclude", "flag", "none"]
_MISSING_EFFECT: dict[str, Effect] = {"exclude": "exclude", "flag": "flag", "ignore": "none"}


class FilterResult(BaseModel):
    filter_id: str
    metric: str
    label: str
    value: float | None
    op: str
    threshold: Threshold | None
    mode: str
    outcome: Outcome
    effect: Effect
    reason: str
    enabled: bool = True  # a disabled filter is still evaluated, for its counts, but never acts


def format_value(value: float, unit: str) -> str:
    if unit == "usd":
        for size, suffix in ((1e12, "tn"), (1e9, "bn"), (1e6, "m")):
            if abs(value) >= size:
                return f"${value / size:.1f}{suffix}"
        return f"${value:,.0f}"
    if unit == "pct":
        return f"{value * 100:.1f}%"
    if unit == "pp":
        return f"{value * 100:+.1f}pp"
    if unit == "x":
        return f"{value:.1f}x"
    if unit == "num":
        return f"{value:.2f}"
    if unit == "years":
        return f"{value:.1f} yrs"
    if unit == "flag":
        return "yes" if value >= 1 else "no"
    return f"{value:g}"


def passes(op: str, value: float, threshold: Threshold) -> bool:
    if op == ">=":
        return value >= threshold
    if op == "<=":
        return value <= threshold
    low, high = threshold
    return low <= value <= high


def _describe(op: str, value: float, threshold: Threshold, ok: bool, unit: str) -> str:
    v = format_value(value, unit)
    if unit == "flag":  # "Listing active no", not "no < yes"
        return v
    if op == "between":
        low, high = (format_value(t, unit) for t in threshold)
        return f"{v} {'within' if ok else 'outside'} {low}–{high}"
    t = format_value(threshold, unit)
    symbol = {(">=", True): "≥", (">=", False): "<", ("<=", True): "≤", ("<=", False): ">"}
    return f"{v} {symbol[(op, ok)]} {t}"


def evaluate(f: Filter, value: float | None, region: str, *, label: str, unit: str,
             filter_id: str | None = None, missing_reason: str = "no data") -> FilterResult:
    """Evaluate one filter for one company. missing_reason explains an UNKNOWN."""
    threshold = f.threshold_for(region)

    def result(outcome: Outcome, effect: Effect, reason: str) -> FilterResult:
        return FilterResult(filter_id=filter_id or f.id, metric=f.metric, label=label,
                            value=value, op=f.op, threshold=threshold, mode=f.mode,
                            outcome=outcome, effect=effect, reason=f"{label} {reason}")

    if value is None:
        effect = "none" if f.mode == "desc" else _MISSING_EFFECT[f.missing]
        return result("UNKNOWN", effect, f"unknown: {missing_reason}")
    if threshold is None:  # descriptive, display only
        return result("INFO", "none", format_value(value, unit))

    ok = passes(f.op, value, threshold)
    effect: Effect = "none" if ok or f.mode == "desc" else \
        ("exclude" if f.mode == "hard" else "flag")
    return result("PASS" if ok else "FAIL", effect, _describe(f.op, value, threshold, ok, unit))
