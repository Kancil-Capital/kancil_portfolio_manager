"""
routers/sentiment_search.py
GET /api/sentiment/search?q=&days=30&min_confidence=0.25&mode=auto — keyword search over stored news
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from postgrest.exceptions import APIError
from pydantic import BeforeValidator, StringConstraints

import services.sentiment_service as sentiment_service
from core.authz import require_permission
from db.models import KeywordSearchResponse

router = APIRouter(
    prefix="/api/sentiment",
    tags=["sentiment"],
    dependencies=[Depends(require_permission("research.read"))],
)

# Stripped before the length check, so "   " is a 422 like ""
SearchQuery = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# Query values arrive as strings: convert before checking against the allowed ints
WindowDays = Annotated[Literal[7, 30, 90], BeforeValidator(int)]
SearchMode = Literal["auto", "theme"]


@router.get("/search", response_model=KeywordSearchResponse, operation_id="searchSentimentKeyword")
def search_sentiment_keyword(
    q: Annotated[SearchQuery, Query(description="Sector name, or a topic in web-search syntax: "
                                                '"quoted phrase", -exclude, OR')],
    days: Annotated[WindowDays, Query(description="Window in whole UTC days, today included")] = 30,
    min_confidence: Annotated[float, Query(ge=0.0, le=1.0)] = 0.25,
    mode: Annotated[SearchMode, Query(
        description="auto: an exact sector name gives the sector view; "
                    "theme: always search article text")] = "auto",
):
    try:
        return sentiment_service.search_keyword(q, days, min_confidence, mode)
    except APIError as e:
        # search_sentiment refuses a q made only of exclusions (e.g. "-recall")
        if e.code != "22023":
            raise
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, e.message) from None
