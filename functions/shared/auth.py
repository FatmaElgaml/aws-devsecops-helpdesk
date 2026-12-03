"""Authorization building blocks (Section 5.3).

Identity comes only from the claims API Gateway validated for us:
sub, email, cognito:groups, custom:queue. Anything missing or unexpected means deny.
"""
from dataclasses import dataclass

from .constants import ADMIN, AGENT, EMPLOYEE, ROLES
from .errors import Unauthorized


@dataclass(frozen=True)
class User:
    sub: str
    email: str
    groups: frozenset
    queue: str

    @property
    def role(self):
        """The single known role, or None. Zero or several known groups means no access."""
        known = [g for g in self.groups if g in ROLES]
        if len(known) == 1:
            return known[0]
        return None


def _parse_groups(raw):
    if raw is None:
        return frozenset()
    if isinstance(raw, (list, tuple, set)):
        return frozenset(str(g) for g in raw)
    text = str(raw).strip().strip("[]")
    parts = [p.strip() for p in text.replace(",", " ").split()]
    return frozenset(p for p in parts if p)


def user_from_event(event):
    claims = ((event.get("requestContext") or {}).get("authorizer") or {}).get("claims") or {}
    sub = claims.get("sub")
    if not sub:
        raise Unauthorized("Unauthorized")
    return User(
        sub=str(sub),
        email=str(claims.get("email", "")),
        groups=_parse_groups(claims.get("cognito:groups")),
        queue=str(claims.get("custom:queue", "")),
    )


def can_view(user, ticket):
    """Object-level authorization (SR-02)."""
    role = user.role
    if role == ADMIN:
        return True
    if role == AGENT:
        return bool(user.queue) and ticket.get("queue") == user.queue
    if role == EMPLOYEE:
        return ticket.get("ownerSub") == user.sub
    return False  # no group, or ambiguous groups: deny
