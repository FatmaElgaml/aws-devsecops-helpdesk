"""Audit helpers. Denied attempts are audited too (SR-02, SR-04, SR-09)."""
import logging

from . import deps, models

log = logging.getLogger()


def record_denied(user, action, resource, request_id, reason):
    try:
        deps.get_repo().put_audit(
            models.audit_item(user.sub, action, resource, "denied", request_id, models.now_dt(), reason)
        )
    except Exception:  # noqa: BLE001 - never turn an authorization refusal into a 500
        log.exception("could not write denied audit event")
