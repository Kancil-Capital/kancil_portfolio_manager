"""
db/supabase.py
Supabase client singleton + typed query helpers for all tables.
"""

import logging
from datetime import datetime

from postgrest import SyncPostgrestClient
from supabase_auth.errors import AuthApiError

from core.config import settings
from supabase import Client, create_client

log = logging.getLogger(__name__)

# ── Client singleton ───────────────────────────────────────────────────────────

_client: Client | None = None


def get_client() -> Client:
    global _client
    if _client is None:
        _client = create_client(settings.supabase_url, settings.supabase_secret_key)
    return _client


def user_client(access_token: str) -> SyncPostgrestClient:
    """A Data API client that acts as the user (publishable key + their token),
    so RLS applies. Close it after use. For group-scoped content only; shared
    market data and every write use the service client above."""
    if not settings.supabase_publishable_key:
        raise RuntimeError("SUPABASE_PUBLISHABLE_KEY is not set")
    return SyncPostgrestClient(
        f"{settings.supabase_url}/rest/v1",
        headers={
            "apikey": settings.supabase_publishable_key,
            "Authorization": f"Bearer {access_token}",
        },
    )


# ── tracked_tickers ────────────────────────────────────────────────────────────

def get_tracked_ticker(ticker: str) -> dict | None:
    rows = (
        get_client()
        .table("tracked_tickers")
        .select("*")
        .eq("ticker", ticker)
        .execute()
        .data
    )
    return rows[0] if rows else None


def insert_tracked_ticker(
    ticker: str,
    added_by: str | None = None,
    added_by_user_id: str | None = None,
    name: str = "",
    sector: str = "",
    region: str = "",
    country: str = "",
) -> bool:
    """Start tracking a ticker. Returns False if it was already tracked (insert …
    on conflict do nothing), so concurrent first visits create one row."""
    rows = (
        get_client()
        .table("tracked_tickers")
        .upsert(
            {
                "ticker": ticker,
                "added_by": added_by,
                "added_by_user_id": added_by_user_id,
                "status": "tracking",
                "sentiment_ready": False,
                "name": name,
                "sector": sector,
                "region": region,
                "country": country,
            },
            on_conflict="ticker",
            ignore_duplicates=True,
        )
        .execute()
        .data
    )
    return bool(rows)


def update_tracked_ticker(ticker: str, **fields) -> None:
    get_client().table("tracked_tickers").update(fields).eq("ticker", ticker).execute()


def delete_tracked_ticker(ticker: str) -> None:
    get_client().table("tracked_tickers").delete().eq("ticker", ticker).execute()


def get_all_tracked_tickers(exclude_untracked: bool = True) -> list[dict]:
    query = get_client().table("tracked_tickers").select("*")
    if exclude_untracked:
        query = query.neq("status", "untracked")
    return query.execute().data or []


# ── authz ──────────────────────────────────────────────────────────────────────

def get_principal(user_id: str) -> dict:
    """Role, permissions and groups for one user (public.get_principal RPC).

    Errors propagate: core.authz must fail closed, never fall back to a role.
    """
    data = get_client().rpc("get_principal", {"p_user": user_id}).execute().data
    if not isinstance(data, dict):
        raise ValueError("get_principal returned no principal")
    return data


def list_groups() -> list[dict]:
    """Every group with its members (public.authz_list_groups). Callers check
    dashboard.firm first; the function is service_role only."""
    data = get_client().rpc("authz_list_groups", {}).execute().data
    if not isinstance(data, list):
        raise ValueError("authz_list_groups returned no list")
    return data


# ── sentiments RPC ─────────────────────────────────────────────────────────────

def get_sentiments_rpc(
    keywords: list[str],
    start_date: datetime,
    end_date: datetime,
) -> list[dict]:
    """
    Call the existing get_sentiments Supabase RPC.
    Returns joined article+sentiment rows.
    """
    try:
        return (
            get_client()
            .rpc(
                "get_sentiments",
                {
                    "keywords": keywords,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                },
            )
            .execute()
            .data
        ) or []
    except Exception as e:
        log.error(f"get_sentiments RPC failed: {e}")
        return []


# ── keyword search ─────────────────────────────────────────────────────────────
# Both RPCs aggregate in SQL and return one JSON value, so there's no paging and
# PostgREST's max_rows never truncates a result. Errors propagate: an empty result
# always means "no matches", never "the query failed".

def search_sentiment(
    q: str, start: datetime, end: datetime, min_confidence: float, article_limit: int
) -> dict:
    """The theme view's numbers for articles matching q in [start, end]
    (public.search_sentiment; the migration documents the shape). A q made only of
    exclusions raises APIError with code 22023."""
    params = {"q": q, "start_ts": start.isoformat(), "end_ts": end.isoformat(),
              "min_conf": min_confidence, "article_limit": article_limit}
    return get_client().rpc("search_sentiment", params).execute().data


def sector_sentiment(
    affected: list[str], start: datetime, end: datetime, min_confidence: float
) -> dict:
    """Per-value sentiment for a sector's tickers and model label in [start, end],
    with 7-day trend means (public.sector_sentiment)."""
    params = {"affected": affected, "start_ts": start.isoformat(), "end_ts": end.isoformat(),
              "min_conf": min_confidence}
    return get_client().rpc("sector_sentiment", params).execute().data


# ── articles (for news feed) ───────────────────────────────────────────────────

def get_articles_paginated(
    ticker: str | None = None,
    sentiment_filter: str | None = None,  # "positive" | "neutral" | "negative"
    source: str | None = None,
    min_confidence: float | None = None,
    sort_by: str = "recent",
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """
    Return (articles, total_count) with optional filters.
    Uses the get_articles_paginated RPC which supports confidence and sort_by.
    """
    rows = (
        get_client()
        .rpc(
            "get_articles_paginated",
            {
                "p_ticker": ticker,
                "p_sentiment": sentiment_filter,
                "p_source": source,
                "p_min_confidence": min_confidence,
                "p_sort_by": sort_by,
                "p_limit": limit,
                "p_offset": offset,
            },
        )
        .execute()
        .data
    ) or []

    total = int(rows[0]["total_count"]) if rows else 0
    articles = [
        {
            "id": str(row["id"]),
            "title": row["title"],
            "url": row["url"],
            "source": row["source"],
            "timestamp": row["timestamp"],
            "sentiment": row["sentiment"],
            "confidence": row["confidence"],
            "tickers": row["tickers"] or [],
        }
        for row in rows
    ]
    return articles, total


def get_articles_for_ticker(ticker: str, limit: int = 20) -> list[dict]:
    """Return recent articles for a ticker (for deep-dive articles panel)."""
    rows = (
        get_client()
        .table("sentiments")
        .select("score, confidence, articles!inner(id, title, url, source, timestamp)")
        .eq("affected", ticker)
        .order("timestamp", desc=True, foreign_table="articles")
        .limit(limit)
        .execute()
        .data
    ) or []

    results = []
    for row in rows:
        article = row.get("articles", {})
        results.append({
            "id": str(article.get("id", "")),
            "title": article.get("title", ""),
            "url": article.get("url", ""),
            "source": article.get("source", ""),
            "timestamp": article.get("timestamp", ""),
            "sentiment": row.get("score", 0.0),
            "confidence": row.get("confidence", 0.0),
        })
    return results


def get_sentiment_article_count(ticker: str) -> int:
    result = (
        get_client()
        .table("sentiments")
        .select("article_id", count="exact")
        .eq("affected", ticker)
        .execute()
    )
    return result.count or 0


# ── eps_cache ──────────────────────────────────────────────────────────────────

def get_eps_cache(ticker: str) -> list[dict]:
    return (
        get_client()
        .table("eps_cache")
        .select("*")
        .eq("ticker", ticker)
        .order("fiscal_date", desc=True)
        .execute()
        .data
    ) or []


def upsert_eps_cache(records: list[dict]) -> None:
    if not records:
        return
    get_client().table("eps_cache").upsert(records, on_conflict="ticker,fiscal_date").execute()


# ── articles (read) ───────────────────────────────────────────────────────────

def get_latest_article_timestamp() -> datetime | None:
    """Return the timestamp of the most recent article, or None if table is empty."""
    from datetime import datetime
    rows = (
        get_client()
        .table("articles")
        .select("timestamp")
        .order("timestamp", desc=True)
        .limit(1)
        .execute()
        .data
    )
    if not rows:
        return None
    raw = rows[0].get("timestamp")
    if not raw:
        return None
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


# ── articles (insert) ──────────────────────────────────────────────────────────

def upsert_articles(articles: list[dict]) -> list[dict]:
    """Upsert articles, return inserted rows (with IDs)."""
    result = (
        get_client()
        .table("articles")
        .upsert(articles, on_conflict="url", ignore_duplicates=True)
        .execute()
    )
    return result.data or []


def delete_articles(article_ids: list[str]) -> None:
    if not article_ids:
        return
    get_client().table("articles").delete().in_("id", article_ids).execute()


def insert_sentiments(sentiments: list[dict]) -> None:
    if not sentiments:
        return
    get_client().table("sentiments").insert(sentiments).execute()


# ── group_tickers ──────────────────────────────────────────────────────────────
# Reads run as the user (RLS: group.read). Writes use the service client; the
# router checks group.watchlist.edit first.

GROUP_TICKER_COLUMNS = (
    "ticker, added_by, added_by_user_id, added_at, tracked_tickers(name, sentiment_ready)"
)


def list_group_tickers(access_token: str, group_id: str) -> list[dict]:
    client = user_client(access_token)
    try:
        return (
            client.from_("group_tickers")
            .select(GROUP_TICKER_COLUMNS)
            .eq("group_id", group_id)
            .order("added_at")
            .execute()
            .data
        ) or []
    finally:
        client.session.close()


def add_group_ticker(group_id: str, ticker: str, user_id: str, email: str | None) -> dict | None:
    """Add a tracked ticker to a group's list. None if it's already there."""
    rows = (
        get_client()
        .table("group_tickers")
        .upsert(
            {"group_id": group_id, "ticker": ticker,
             "added_by_user_id": user_id, "added_by": email},
            on_conflict="group_id,ticker",
            ignore_duplicates=True,
        )
        .execute()
        .data
    )
    return rows[0] if rows else None


def remove_group_ticker(group_id: str, ticker: str) -> dict | None:
    """Remove a ticker from one group's list and return the row that was removed,
    or None if it wasn't there. The tracked ticker and other groups' lists stay."""
    rows = (
        get_client()
        .table("group_tickers")
        .delete()
        .eq("group_id", group_id)
        .eq("ticker", ticker)
        .execute()
        .data
    )
    return rows[0] if rows else None


def restore_group_ticker(group_id: str, row: dict) -> dict | None:
    """Put back a row returned by remove_group_ticker, with its original
    attribution and date. None if the ticker is on the list again already."""
    rows = (
        get_client()
        .table("group_tickers")
        .upsert(
            {"group_id": group_id, "ticker": row["ticker"],
             "added_by_user_id": row.get("added_by_user_id"), "added_by": row.get("added_by"),
             "added_at": row["added_at"]},
            on_conflict="group_id,ticker",
            ignore_duplicates=True,
        )
        .execute()
        .data
    )
    return rows[0] if rows else None


def list_all_group_tickers(access_token: str) -> list[dict]:
    """Every group_tickers row the user may read: RLS returns all groups only
    for groups.read_all (admins)."""
    client = user_client(access_token)
    try:
        return (
            client.from_("group_tickers")
            .select("group_id, " + GROUP_TICKER_COLUMNS)
            .order("added_at")
            .execute()
            .data
        ) or []
    finally:
        client.session.close()


# ── Admin console (all service_role; routers/admin.py checks permissions first,
#    and the authz_* write functions check them again) ───────────────────────────

def _rpc(name: str, params: dict):
    return get_client().rpc(name, params).execute().data


def list_users() -> list[dict]:
    return _rpc("authz_list_users", {}) or []


def list_audit(limit: int = 100, before: int | None = None) -> list[dict]:
    return _rpc("authz_list_audit", {"p_limit": limit, "p_before": before}) or []


def set_role(actor: str, target: str, role: str) -> None:
    _rpc("authz_set_role", {"p_actor": actor, "p_target": target, "p_role": role})


def set_membership(actor: str, group: str, target: str, role: str | None) -> None:
    _rpc("authz_set_membership",
         {"p_actor": actor, "p_group": group, "p_target": target, "p_role": role})


def create_group(actor: str, slug: str, name: str) -> str:
    return _rpc("authz_create_group", {"p_actor": actor, "p_slug": slug, "p_name": name})


def rename_group(actor: str, group: str, name: str) -> None:
    _rpc("authz_rename_group", {"p_actor": actor, "p_group": group, "p_name": name})


def delete_group(actor: str, group: str) -> None:
    _rpc("authz_delete_group", {"p_actor": actor, "p_group": group})


def record_account_action(actor: str, action: str, target: str, detail: dict | None) -> None:
    _rpc("authz_record",
         {"p_actor": actor, "p_action": action, "p_target": target, "p_detail": detail})


def invite_user(email: str, redirect_to: str) -> str:
    """Send a Supabase Auth invite whose link lands on `redirect_to`; returns
    the new user's id."""
    response = get_client().auth.admin.invite_user_by_email(email, {"redirect_to": redirect_to})
    return str(response.user.id)


def delete_auth_user(user_id: str) -> None:
    get_client().auth.admin.delete_user(user_id)


def user_exists(user_id: str) -> bool:
    try:
        return get_client().auth.admin.get_user_by_id(user_id).user is not None
    except AuthApiError as e:
        if e.status == 404 or e.code == "user_not_found":
            return False
        raise


def set_banned(user_id: str, banned: bool) -> None:
    # ~100 years; "none" lifts the ban
    get_client().auth.admin.update_user_by_id(
        user_id, {"ban_duration": "876000h" if banned else "none"}
    )


# ── screener_universe ──────────────────────────────────────────────────────────

def get_screener_universe(cycle: str) -> list[dict]:
    return (
        get_client().table("screener_universe").select("*").eq("cycle", cycle).execute().data
    ) or []


def replace_screener_universe(cycle: str, rows: list[dict]) -> None:
    """Upsert this cycle's rows, then delete listings that are no longer in it."""
    get_client().table("screener_universe").upsert(rows, on_conflict="cycle,ticker").execute()
    (
        get_client()
        .table("screener_universe")
        .delete()
        .eq("cycle", cycle)
        .not_.in_("ticker", [r["ticker"] for r in rows])
        .execute()
    )


# ── screener_snapshot ──────────────────────────────────────────────────────────

def get_screener_snapshots(cycle: str) -> list[dict]:
    return (
        get_client().table("screener_snapshot").select("*").eq("cycle", cycle).execute().data
    ) or []


def upsert_screener_snapshot(row: dict) -> None:
    get_client().table("screener_snapshot").upsert(row, on_conflict="cycle,ticker").execute()


# ── price_cache ────────────────────────────────────────────────────────────────

def get_price_cache(tickers: list[str]) -> list[dict]:
    return (
        get_client().table("price_cache").select("*").in_("ticker", tickers).execute().data
    ) or []


def upsert_price_cache(rows: list[dict]) -> None:
    get_client().table("price_cache").upsert(rows, on_conflict="ticker").execute()
