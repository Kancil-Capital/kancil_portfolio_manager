"""
routers/overview.py
GET /api/overview — the fund overview: every team's progress and the tickers
tracked across teams. Needs dashboard.firm (the CIO).

Read-only. Group lists are read as the user (RLS lets groups.read_all see every
group); the team roster comes from the service-only authz_list_groups.
Market snapshots are the same cached ones the team dashboards use.
"""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends

import db.supabase as db
from core.auth import get_bearer_token
from core.authz import Principal, require_permission
from db.models import Overview, OverviewMember, OverviewTeam, OverviewTicker
from routers.groups import get_snapshot

router = APIRouter(prefix="/api/overview", tags=["overview"])


def _parse_time(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


@router.get("", response_model=Overview, operation_id="getOverview")
def get_overview(
    _: Principal = Depends(require_permission("dashboard.firm")),
    token: str = Depends(get_bearer_token),
) -> Overview:
    groups = db.list_groups()
    rows = db.list_all_group_tickers(token)
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)

    by_group: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_group[str(r["group_id"])].append(r)

    teams = []
    for g in groups:
        mine = by_group.get(str(g["id"]), [])
        added = [t for t in (_parse_time(r.get("added_at")) for r in mine) if t]
        teams.append(OverviewTeam(
            id=g["id"],
            slug=g["slug"],
            name=g["name"],
            members=[OverviewMember(**m) for m in g.get("members") or []],
            tracked=len(mine),
            added_this_week=sum(t >= week_ago for t in added),
            last_activity=max(added).isoformat() if added else None,
        ))

    slug_of = {str(g["id"]): g["slug"] for g in groups}
    order = {g["slug"]: i for i, g in enumerate(groups)}   # groups come sorted by name
    by_ticker: dict[str, dict] = {}
    for r in rows:
        entry = by_ticker.setdefault(r["ticker"], {
            "name": (r.get("tracked_tickers") or {}).get("name") or r["ticker"], "teams": set(),
        })
        slug = slug_of.get(str(r["group_id"]))
        if slug:
            entry["teams"].add(slug)

    symbols = sorted(by_ticker, key=lambda t: (-len(by_ticker[t]["teams"]), t))
    with ThreadPoolExecutor(max_workers=8) as pool:
        snapshots = dict(zip(symbols, pool.map(get_snapshot, symbols)))

    return Overview(
        teams=teams,
        tickers=[
            OverviewTicker(
                ticker=t,
                name=by_ticker[t]["name"],
                teams=sorted(by_ticker[t]["teams"], key=lambda s: order.get(s, len(order))),
                snapshot=snapshots[t],
            )
            for t in symbols
        ],
    )
