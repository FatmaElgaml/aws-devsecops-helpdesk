"""Ticket state-change rules (Sections 2.8 and 5.3): who may do which transition."""
from dataclasses import dataclass
from typing import Optional

from .auth import can_view
from .constants import (
    ADMIN, AGENT, ALLOWED_TRANSITIONS, CLOSED, EMPLOYEE, IN_PROGRESS, OPEN, REOPEN_WINDOW_DAYS,
    RESOLVED,
)
from .errors import BadRequest, Forbidden, NotFound
from .models import parse_iso


@dataclass(frozen=True)
class Plan:
    new_status: Optional[str]
    new_assignee: Optional[str]


def _within_reopen_window(ticket, now):
    resolved_at = ticket.get("resolvedAt")
    if not resolved_at:
        return False
    return (now - parse_iso(resolved_at)).days < REOPEN_WINDOW_DAYS


def plan_patch(user, ticket, changes, now):
    """Return what to change, or raise NotFound (404), Forbidden (403) or BadRequest (400).

    `changes` is already validated: only `status` and/or `assigneeSub`.
    """
    if not can_view(user, ticket):
        raise NotFound("Ticket not found")  # same answer as a missing ticket

    role = user.role
    current = ticket["status"]
    new_status = changes.get("status")
    new_assignee = changes.get("assigneeSub")

    # --- Employee (owner): reopen (T4) or close (T5) only -------------------------------
    if role == EMPLOYEE:
        if new_assignee is not None or new_status is None:
            raise Forbidden("Action not allowed")
        if current == RESOLVED and new_status == IN_PROGRESS:
            if _within_reopen_window(ticket, now):
                return Plan(IN_PROGRESS, None)
            raise Forbidden("The reopen period has passed")
        if current == RESOLVED and new_status == CLOSED:
            return Plan(CLOSED, None)
        raise Forbidden("Action not allowed")

    if role not in (AGENT, ADMIN):
        raise Forbidden("Action not allowed")

    # --- Agent / Admin -------------------------------------------------------------------
    if current == CLOSED:
        raise BadRequest("Ticket is closed")
    if new_status is not None and new_status not in ALLOWED_TRANSITIONS[current]:
        raise BadRequest("Transition not allowed")

    # Reopening is for the owner only (T4).
    if current == RESOLVED and new_status == IN_PROGRESS:
        raise Forbidden("Only the requester can reopen a ticket")

    if role == AGENT:
        if new_status == CLOSED:
            raise Forbidden("Only admins or the requester can close a ticket")
        if new_assignee is not None and new_assignee != user.sub:
            raise Forbidden("Agents can only assign tickets to themselves")
        if new_status == IN_PROGRESS:  # T2: the agent claims it
            return Plan(IN_PROGRESS, user.sub)
        if new_status == RESOLVED:  # T3
            if ticket["queue"] == "ACCESS":
                raise Forbidden("Only admins can resolve ACCESS tickets")  # SR-04
            if ticket.get("assigneeSub") != user.sub:
                raise Forbidden("Only the assigned agent can resolve a ticket")
            return Plan(RESOLVED, None)
        return Plan(None, new_assignee)  # assignee-only change to self

    # Admin
    if new_status == IN_PROGRESS and current == OPEN:  # T2: admin assigns it
        assignee = new_assignee or ticket.get("assigneeSub")
        if not assignee:
            raise BadRequest("assigneeSub is required")
        return Plan(IN_PROGRESS, assignee)
    return Plan(new_status, new_assignee)
