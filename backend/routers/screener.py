"""
routers/screener.py
GET  /api/screener/definitions  — theme, filters, pathways and metric panel text
GET  /api/screener/results      — the screen for the current config (cached)
POST /api/screener/run          — the screen for an edited config (the page's live edits)
POST /api/screener/cycle        — build the cycle's universe and scrape it (screener.manage)

Every route needs research.read, as the other research endpoints do.
"""

import logging
import threading

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from core.authz import require_permission
from screener import pipeline, scrape, universe
from screener.config import ScreenerConfig
from screener.config_loader import check_metrics, get_config
from screener.metrics import REGISTRY
from screener.panels import EMPTY_PANEL, get_panels
from screener.pipeline import ScreenerRun

log = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/screener",
    tags=["screener"],
    dependencies=[Depends(require_permission("research.read"))],
)


class MetricDefinition(BaseModel):
    key: str
    label: str
    unit: str
    factor: str
    definition: str
    why: str
    limitations: str
    interpretation: str
    false_exclusions: str
    slider: tuple[float, float, float]  # min, max, step for the threshold slider
    default_op: str
    default_threshold: float


class ScreenerDefinitions(BaseModel):
    config: ScreenerConfig  # the YAML config: the page's defaults and its Reset target
    metrics: list[MetricDefinition]


class CycleBuildStarted(BaseModel):
    cycle: str
    status: str


_build_lock = threading.Lock()


def build_cycle(config: ScreenerConfig) -> None:
    """Universe, then scrape of listings not scraped yet. One build at a time."""
    if not _build_lock.acquire(blocking=False):
        log.warning("Screener cycle build already running")
        return
    try:
        universe.run_universe_build(config)
        scrape.run_cycle_scrape(config)
        pipeline.invalidate_cache()
    except Exception as e:
        log.error(f"Screener cycle build failed: {e}")
    finally:
        _build_lock.release()


def _metric_definition(m, panel) -> MetricDefinition:
    return MetricDefinition(
        key=m.key, label=m.label, unit=m.unit, factor=m.factor, definition=m.definition,
        why=m.why, limitations=m.limitations, interpretation=panel.interpretation,
        false_exclusions=panel.false_exclusions, slider=panel.slider,
        default_op=panel.default.op, default_threshold=panel.default.threshold,
    )


@router.get("/definitions", response_model=ScreenerDefinitions,
            operation_id="getScreenerDefinitions")
def get_definitions():
    panels = get_panels()
    return ScreenerDefinitions(
        config=get_config(),
        metrics=[_metric_definition(m, panels.get(m.key, EMPTY_PANEL)) for m in REGISTRY.values()],
    )


def _json(run: ScreenerRun) -> Response:
    # The run is already a validated model; returning JSON directly skips FastAPI
    # re-validating ~2 MB of results on every slider move
    return Response(content=run.model_dump_json(), media_type="application/json")


@router.get("/results", response_model=ScreenerRun, operation_id="getScreenerResults")
def get_results():
    return _json(pipeline.get_results(get_config()))


@router.post("/run", response_model=ScreenerRun, operation_id="runScreener")
def run_screener(config: ScreenerConfig):
    """Screen with an edited config. Nothing is saved: the YAML stays the source of truth."""
    current = get_config().cycle
    if config.cycle != current:  # each cycle's data stays in memory, so only the current one
        raise HTTPException(status_code=422, detail=f"Only cycle {current} can be screened")
    try:
        check_metrics(config)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return _json(pipeline.get_results(config))


@router.post("/cycle", response_model=CycleBuildStarted, status_code=202,
             operation_id="buildScreenerCycle",
             dependencies=[Depends(require_permission("screener.manage"))])
def start_cycle_build():
    if _build_lock.locked():
        raise HTTPException(status_code=409, detail="A cycle build is already running")
    config = get_config()
    threading.Thread(target=build_cycle, args=(config,), name="screener-cycle-build",
                     daemon=True).start()
    return CycleBuildStarted(cycle=config.cycle, status="started")
