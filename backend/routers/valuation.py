"""
routers/valuation.py
GET  /api/valuation/{ticker}/workbook  — Excel valuation workbook for a tracked ticker
"""

from fastapi import APIRouter, Depends, HTTPException, Response

import db.supabase as db
from core.authz import require_permission
from core.sector_multiples import default_multiples
from services.financials_service import FinancialsUnavailable, get_financials
from services.workbook_service import build_workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

router = APIRouter(
    prefix="/api/valuation",
    tags=["valuation"],
    dependencies=[Depends(require_permission("research.read"))],
)


@router.get(
    "/{ticker}/workbook",
    operation_id="downloadValuationWorkbook",
    response_class=Response,
    responses={200: {"content": {XLSX: {}}}},
)
def download_valuation_workbook(ticker: str) -> Response:
    ticker = ticker.upper()
    tracked = db.get_tracked_ticker(ticker)
    if not tracked or tracked.get("status") == "untracked":
        raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' not tracked")
    try:
        fin = get_financials(ticker)
    except FinancialsUnavailable as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    targets = default_multiples(fin.company.sector, pe_only=fin.model_fit is not None)
    return Response(
        build_workbook(fin, targets),
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{ticker} valuation.xlsx"'},
    )
