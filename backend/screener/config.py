"""
screener/config.py
Pydantic schema for backend/config/screener_config.yaml.

A filter is data: a metric key, an operator, a threshold (optionally per region),
a mode and a missing-data rule. One engine evaluates every filter the same way.
"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

Op = Literal[">=", "<=", "between"]
Mode = Literal["hard", "soft", "desc"]  # hard excludes, soft flags, desc is display only
Missing = Literal["exclude", "flag", "ignore"]  # what an UNKNOWN result does
Threshold = float | tuple[float, float]


class Filter(BaseModel):
    id: str
    metric: str  # key into the metric registry
    op: Op = ">="
    threshold: Threshold | None = None
    by_region: dict[str, Threshold] = Field(default_factory=dict)  # overrides threshold
    mode: Mode = "soft"
    missing: Missing = "flag"
    enabled: bool = True
    rationale: str = ""
    limitations: str = ""

    @model_validator(mode="after")
    def _threshold_matches_op(self) -> "Filter":
        if self.mode != "desc" and self.threshold is None:
            raise ValueError(f"filter '{self.id}' needs a threshold unless its mode is desc")
        for value in [self.threshold, *self.by_region.values()]:
            if value is None:
                continue
            if self.op == "between":
                if not isinstance(value, tuple) or value[0] > value[1]:
                    raise ValueError(f"filter '{self.id}': 'between' needs [low, high]")
            elif isinstance(value, tuple):
                raise ValueError(f"filter '{self.id}': '{self.op}' needs a single number")
        return self

    def threshold_for(self, region: str) -> Threshold | None:
        return self.by_region.get(region, self.threshold)


class EligibilityFilter(Filter):
    stage: Literal[1, 2]


class Pathway(BaseModel):
    id: str
    label: str
    enabled: bool = True
    thesis: str = ""  # what the analyst is betting on
    risk: str = ""  # the main way this philosophy goes wrong
    # Only enabled hard conditions decide membership; a pathway without one
    # shortlists nobody (the page says so rather than rejecting the edit)
    conditions: list[Filter]

    @model_validator(mode="after")
    def _hard_conditions_exclude_unknowns(self) -> "Pathway":
        # A hard condition decides membership, so missing data must block it unless
        # the config says otherwise: a company never scraped can't qualify by default
        for c in self.conditions:
            if c.mode == "hard" and "missing" not in c.model_fields_set:
                c.missing = "exclude"
        return self


class Theme(BaseModel):
    name: str
    sectors: list[str] = Field(min_length=1, max_length=2)


class Universe(BaseModel):
    regions: list[Literal["us", "gb"]] = Field(min_length=1)
    # Allow-list of Yahoo exchange codes, in order of preference when one company
    # has several listings (put the home exchange first: BP.L before the BP ADR)
    exchanges: list[str] = Field(min_length=1)
    page_size: int = Field(default=250, ge=1, le=250)


class ScreenerConfig(BaseModel):
    cycle: str
    theme: Theme
    universe: Universe
    eligibility: list[EligibilityFilter]
    pathways: list[Pathway]

    @model_validator(mode="after")
    def _ids_and_regions(self) -> "ScreenerConfig":
        ids = [f.id for f in self.eligibility] + [p.id for p in self.pathways]
        for p in self.pathways:
            ids += [f"{p.id}.{c.id}" for c in p.conditions]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate ids: {', '.join(duplicates)}")

        for f in self.all_filters():
            unknown = set(f.by_region) - set(self.universe.regions)
            if unknown:
                raise ValueError(f"filter '{f.id}' has thresholds for unknown regions {unknown}")
        return self

    def all_filters(self) -> list[Filter]:
        return [*self.eligibility, *(c for p in self.pathways for c in p.conditions)]

    def metric_keys(self) -> set[str]:
        return {f.metric for f in self.all_filters()}
