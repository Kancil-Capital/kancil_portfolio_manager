"""
routers/admin.py — the admin console (issue #8), under /api/admin.

Users (users.manage; inviting needs users.invite)
    GET    /users                       list accounts with role, teams and status
    POST   /users                       invite; Analyst (member) by default, optionally into a team
    PATCH  /users/{user_id}/role        set member or readonly
    POST   /users/{user_id}/disable     lock the account out
    POST   /users/{user_id}/enable
Teams (groups.manage)
    GET    /groups                      teams with members
    POST   /groups                      create
    PATCH  /groups/{group_id}           rename
    DELETE /groups/{group_id}           delete (only when empty)
    PUT    /groups/{group_id}/members/{user_id}   add, or change pm/analyst
    DELETE /groups/{group_id}/members/{user_id}
Audit (audit.read)
    GET    /audit                       newest first, paged with ?before=

Every change goes through a public.authz_* function, which re-checks the
actor's permission, enforces the anti-escalation rules (nobody edits their own
role or memberships; admin only from a direct DB session) and writes the
audit log. After a change the target's cached principal is dropped, so it
applies on their next request. Members can be added or removed at any time
(no cycle-date window yet).
"""

import logging
from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from postgrest.exceptions import APIError
from supabase_auth.errors import AuthApiError

import db.supabase as db
from core.authz import Principal, invalidate_principal, require_permission
from core.config import settings
from db.models import (
    AdminGroup,
    AdminUser,
    AuditEntry,
    CreateGroupRequest,
    InvitedUser,
    InviteUserRequest,
    OverviewMember,
    RenameGroupRequest,
    SetMemberRequest,
    SetRoleRequest,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])

# Postgres error codes raised by the authz_* functions → HTTP
_STATUS = {
    "42501": status.HTTP_403_FORBIDDEN,      # not allowed (incl. self-edits, admin)
    "P0002": status.HTTP_404_NOT_FOUND,      # group not found
    "23505": status.HTTP_409_CONFLICT,       # slug taken
    "55000": status.HTTP_409_CONFLICT,       # group not empty
    "23503": status.HTTP_404_NOT_FOUND,      # unknown user
    "23514": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "22004": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "22023": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


# GoTrue error codes for "there is already an account with this address"
_EMAIL_TAKEN = {"email_exists", "user_already_exists"}


@contextmanager
def _authz_errors():
    """Turn a refusal from the database into the matching HTTP error."""
    try:
        yield
    except APIError as e:
        code = _STATUS.get(str(e.code))
        if code is None:
            raise
        detail = e.message or "Not allowed"
        if e.code == "23505":
            detail = "A team with that short name already exists"
        raise HTTPException(code, detail) from None


def set_password_url() -> str:
    """Where the invite link lands: the page where new people choose a password."""
    if settings.invite_links_would_point_at_localhost:
        # Left at the local default against a remote Supabase, every invite email
        # would link to localhost and nobody could finish signing up
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "APP_URL isn't set on the server, so invite links would point at localhost",
        )
    return f"{settings.app_url.rstrip('/')}/set-password"


def _target_role(user_id: UUID) -> str:
    return db.get_principal(str(user_id))["role"]


# ── Users ──────────────────────────────────────────────────────────────────────

@router.get("/users", response_model=list[AdminUser], operation_id="listUsers")
def list_users(_: Principal = Depends(require_permission("users.manage"))) -> list[AdminUser]:
    return [AdminUser(**u) for u in db.list_users()]


@router.post(
    "/users", response_model=InvitedUser, status_code=status.HTTP_201_CREATED,
    operation_id="inviteUser",
)
def invite_user(
    body: InviteUserRequest,
    actor: Principal = Depends(require_permission("users.invite")),
) -> InvitedUser:
    email = body.email  # trimmed and lower-cased by the model
    # Everything that can be refused is checked before the invite email goes out,
    # because an invite can't be taken back
    if body.group_id and not actor.has("groups.manage"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission: groups.manage")
    if body.role != "readonly" and not actor.has("users.manage"):
        # Only readonly is the database default; any other role is set afterwards
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission: users.manage")
    if body.group_id and not any(str(g["id"]) == str(body.group_id) for g in db.list_groups()):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Group not found")
    # Supabase Auth re-sends an invite to an address that hasn't accepted yet
    # and returns that existing account, which would then be changed (or, on a
    # failure below, deleted). Refuse any address that already has an account.
    if any((u.get("email") or "").lower() == email for u in db.list_users()):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{email} already has an account")
    redirect_to = set_password_url()
    try:
        user_id = db.invite_user(email, redirect_to)
    except AuthApiError as e:
        if e.code in _EMAIL_TAKEN:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{email} already has an account"
            ) from None
        if 400 <= (e.status or 0) < 500:
            # Another refusal from Supabase Auth (an address it rejects, ...):
            # report it as it is rather than as a duplicate
            raise HTTPException(e.status, e.message or "The invite was refused") from None
        raise
    me = str(actor.user_id)
    # New accounts start readonly (database rule); Analyst is the default here
    try:
        with _authz_errors():
            if body.role != "readonly":
                db.set_role(me, user_id, body.role)
            if body.group_id:
                db.set_membership(me, str(body.group_id), user_id, "analyst")
        # Inside the try: an invite that can't be logged is taken back too
        db.record_account_action(me, "users.invite", user_id,
                                 {"email": email, "role": body.role,
                                  "group_id": str(body.group_id) if body.group_id else None})
    except Exception:
        # A half-set-up account would block a retry ("already has an account"),
        # so take it back; the invite email can't be
        try:
            db.delete_auth_user(user_id)
        except Exception:
            log.exception("Could not remove %s after a failed invite", user_id)
        raise
    return InvitedUser(user_id=user_id)


@router.patch("/users/{user_id}/role", status_code=204, operation_id="setUserRole")
def set_user_role(
    user_id: UUID, body: SetRoleRequest,
    actor: Principal = Depends(require_permission("users.manage")),
) -> Response:
    with _authz_errors():
        db.set_role(str(actor.user_id), str(user_id), body.role)
    invalidate_principal(user_id)
    return Response(status_code=204)


def _set_disabled(user_id: UUID, actor: Principal, disabled: bool) -> None:
    if user_id == actor.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot disable or enable yourself")
    if not db.user_exists(str(user_id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if _target_role(user_id) == "admin":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "admin accounts can only be changed from a direct database session",
        )
    db.set_banned(str(user_id), disabled)
    try:
        db.record_account_action(str(actor.user_id),
                                 "users.disable" if disabled else "users.enable",
                                 str(user_id), None)
    except Exception:
        # Every account change is in the audit log: undo one that can't be logged
        try:
            db.set_banned(str(user_id), not disabled)
        except Exception:
            log.exception("Could not undo the %s of %s after the audit log failed",
                          "disable" if disabled else "enable", user_id)
        raise
    invalidate_principal(user_id)


@router.post("/users/{user_id}/disable", status_code=204, operation_id="disableUser")
def disable_user(
    user_id: UUID, actor: Principal = Depends(require_permission("users.manage")),
) -> Response:
    _set_disabled(user_id, actor, True)
    return Response(status_code=204)


@router.post("/users/{user_id}/enable", status_code=204, operation_id="enableUser")
def enable_user(
    user_id: UUID, actor: Principal = Depends(require_permission("users.manage")),
) -> Response:
    _set_disabled(user_id, actor, False)
    return Response(status_code=204)


# ── Teams ──────────────────────────────────────────────────────────────────────

@router.get("/groups", response_model=list[AdminGroup], operation_id="listAdminGroups")
def list_groups(_: Principal = Depends(require_permission("groups.manage"))) -> list[AdminGroup]:
    return [
        AdminGroup(id=g["id"], slug=g["slug"], name=g["name"],
                   members=[OverviewMember(**m) for m in g.get("members") or []])
        for g in db.list_groups()
    ]


@router.post(
    "/groups", response_model=AdminGroup, status_code=status.HTTP_201_CREATED,
    operation_id="createGroup",
)
def create_group(
    body: CreateGroupRequest, actor: Principal = Depends(require_permission("groups.manage")),
) -> AdminGroup:
    with _authz_errors():
        group_id = db.create_group(str(actor.user_id), body.slug, body.name)
    return AdminGroup(id=group_id, slug=body.slug, name=body.name.strip(), members=[])


@router.patch("/groups/{group_id}", status_code=204, operation_id="renameGroup")
def rename_group(
    group_id: UUID, body: RenameGroupRequest,
    actor: Principal = Depends(require_permission("groups.manage")),
) -> Response:
    members = [
        m["user_id"] for g in db.list_groups() if str(g["id"]) == str(group_id)
        for m in g.get("members") or []
    ]
    with _authz_errors():
        db.rename_group(str(actor.user_id), str(group_id), body.name)
    # The team's name is part of each member's cached principal (nav, /api/me)
    for user_id in members:
        invalidate_principal(user_id)
    return Response(status_code=204)


@router.delete("/groups/{group_id}", status_code=204, operation_id="deleteGroup")
def delete_group(
    group_id: UUID, actor: Principal = Depends(require_permission("groups.manage")),
) -> Response:
    with _authz_errors():
        db.delete_group(str(actor.user_id), str(group_id))
    return Response(status_code=204)


@router.put("/groups/{group_id}/members/{user_id}", status_code=204, operation_id="setGroupMember")
def set_group_member(
    group_id: UUID, user_id: UUID, body: SetMemberRequest,
    actor: Principal = Depends(require_permission("groups.manage")),
) -> Response:
    with _authz_errors():
        db.set_membership(str(actor.user_id), str(group_id), str(user_id), body.role)
    invalidate_principal(user_id)
    return Response(status_code=204)


@router.delete(
    "/groups/{group_id}/members/{user_id}", status_code=204, operation_id="removeGroupMember",
)
def remove_group_member(
    group_id: UUID, user_id: UUID,
    actor: Principal = Depends(require_permission("groups.manage")),
) -> Response:
    with _authz_errors():
        db.set_membership(str(actor.user_id), str(group_id), str(user_id), None)
    invalidate_principal(user_id)
    return Response(status_code=204)


# ── Audit ──────────────────────────────────────────────────────────────────────

@router.get("/audit", response_model=list[AuditEntry], operation_id="listAuditLog")
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    before: int | None = Query(default=None, ge=1),
    _: Principal = Depends(require_permission("audit.read")),
) -> list[AuditEntry]:
    return [
        AuditEntry(**{**e, "at": str(e["at"])})
        for e in db.list_audit(limit, before)
    ]
