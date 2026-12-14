"""
routers/me.py
GET /api/me — the caller's role, groups and permissions.

For the frontend's UX only (nav, landing page, hiding controls). Every endpoint
still enforces its own permission.
"""

from fastapi import APIRouter, Depends

from core.authz import Principal, get_principal
from db.models import Me, MeGroup

router = APIRouter(prefix="/api/me", tags=["me"])


@router.get("", response_model=Me, operation_id="getMe")
def get_me(principal: Principal = Depends(get_principal)) -> Me:
    return Me(
        user_id=principal.user_id,
        email=principal.email,
        role=principal.role,
        permissions=sorted(principal.permissions),
        groups=[
            MeGroup(
                id=g.id, slug=g.slug, name=g.name, role=g.role,
                permissions=sorted(g.permissions),
            )
            for g in principal.groups
        ],
    )
