"""
core/authz.py
Authorization: who the caller is and what they may do.

The database (authz schema, see the authz migration) is the source of truth.
`public.get_principal` returns a user's global role, permissions and groups; this
module caches it per user for PRINCIPAL_TTL_SECONDS, so a revoked permission
stops working within that time. Roles are never read from the JWT
(`app_metadata` / `user_metadata`): `user_metadata` is editable by the user.

Endpoints declare what they need:

    @router.get("/admin/users", dependencies=[Depends(require_permission("users.manage"))])

    @router.post("/groups/{group_id}/tickers")
    def add(
        group_id: UUID,
        principal: Principal = Depends(require_group_permission("group.watchlist.edit")),
    ): ...

The cache lives in this process's memory, so it assumes a single backend
instance (like the ticker and PEAD caches). With several instances, a revocation
or invalidate_principal() only reaches the instance that handled it until the TTL
runs out.
"""

import logging
import threading
import time
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, status

import db.supabase as db
from core.auth import get_current_user

log = logging.getLogger(__name__)

PRINCIPAL_TTL_SECONDS = 30.0

AppRole = Literal["admin", "cio", "member", "readonly"]
GroupRole = Literal["pm", "analyst"]

APP_ROLES: frozenset[str] = frozenset({"admin", "cio", "member", "readonly"})
GROUP_ROLES: frozenset[str] = frozenset({"pm", "analyst"})


# ── Principal ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class GroupMembership:
    id: UUID
    slug: str
    name: str
    role: GroupRole
    permissions: frozenset[str]


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    email: str | None
    role: AppRole
    permissions: frozenset[str]
    groups: tuple[GroupMembership, ...]

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def membership(self, group_id: UUID) -> GroupMembership | None:
        return next((g for g in self.groups if g.id == group_id), None)

    def has_group(self, group_id: UUID, permission: str) -> bool:
        """Mirrors authz.user_has_group_permission: a member's group permissions,
        plus group.read on any group for groups.read_all (CIO View-as, read-only).

        Unlike the SQL version this doesn't check that the group exists: for
        groups.read_all, an unknown group passes and its content is simply empty.
        """
        g = self.membership(group_id)
        if g is not None and permission in g.permissions:
            return True
        return permission == "group.read" and self.has("groups.read_all")


def _parse_principal(data: dict, email: str | None) -> Principal:
    """Build a Principal from get_principal's JSON. Anything unexpected raises,
    so a malformed response fails closed instead of granting access."""
    role = data["role"]
    if role not in APP_ROLES:
        raise ValueError(f"unknown role {role!r}")
    groups = []
    for g in data.get("groups") or []:
        if g["role"] not in GROUP_ROLES:
            raise ValueError(f"unknown group role {g['role']!r}")
        groups.append(GroupMembership(
            id=UUID(g["id"]),
            slug=g["slug"],
            name=g["name"],
            role=g["role"],
            permissions=frozenset(g.get("permissions") or []),
        ))
    return Principal(
        user_id=UUID(str(data["user_id"])),
        email=email,
        role=role,
        permissions=frozenset(data.get("permissions") or []),
        groups=tuple(groups),
    )


# ── Cache ──────────────────────────────────────────────────────────────────────

# user id -> (monotonic expiry, raw get_principal JSON)
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def invalidate_principal(user_id: str | UUID) -> None:
    """Drop one user's cached principal, e.g. right after changing their role."""
    with _lock:
        _cache.pop(str(user_id), None)


def clear_principal_cache() -> None:
    with _lock:
        _cache.clear()


def _fetch(user_id: str) -> dict:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(user_id)
        if hit and hit[0] > now:
            return hit[1]
    data = db.get_principal(user_id)  # outside the lock: it's a network call
    with _lock:
        _cache[user_id] = (time.monotonic() + PRINCIPAL_TTL_SECONDS, data)
    return data


def load_principal(claims: dict) -> Principal:
    """The Principal for verified JWT claims. Raises 503 if it can't be loaded.

    For transports where dependencies don't run (the WebSocket); HTTP routes use
    the get_principal dependency.
    """
    user_id = claims.get("sub")
    if not user_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    try:
        data = _fetch(str(user_id))
        principal = _parse_principal(data, claims.get("email"))
    except Exception:
        # A failed lookup isn't cached, and never falls back to a default role
        invalidate_principal(user_id)
        log.exception("Could not load the principal for user %s", user_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not check your permissions")
    # A disabled account's token may not have expired yet; refuse it anyway
    if data.get("disabled"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is disabled")
    return principal


# ── Dependencies ───────────────────────────────────────────────────────────────

def get_principal(claims: dict = Depends(get_current_user)) -> Principal:
    return load_principal(claims)


def _forbidden(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, detail)


def require_permission(permission: str):
    """Dependency: the caller has this global permission (else 403)."""

    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has(permission):
            raise _forbidden(f"Missing permission: {permission}")
        return principal

    return dependency


def require_group_permission(permission: str):
    """Dependency: the caller has this permission in the group named by the
    `group_id` path parameter (else 403)."""

    def dependency(group_id: UUID, principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has_group(group_id, permission):
            raise _forbidden(f"Missing group permission: {permission}")
        return principal

    return dependency
