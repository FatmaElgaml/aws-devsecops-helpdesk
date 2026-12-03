"""Ticket events for the notification worker (interface contract, Section 7.2).

Messages carry IDs and status only. Never the title or description (PR-01).
"""
import json
import logging
import os

from . import deps
from .models import new_id, to_iso, now_dt

log = logging.getLogger()

EVENT_TYPES = ("TICKET_CREATED", "TICKET_UPDATED", "COMMENT_ADDED")


def build_event(event_type, ticket):
    return {
        "eventId": new_id(),
        "type": event_type,
        "ticketId": ticket["ticketId"],
        "queue": ticket["queue"],
        "status": ticket["status"],
        "ownerEmail": ticket.get("ownerEmail", ""),
        "at": to_iso(now_dt()),
    }


def publish(event_type, ticket):
    """Best effort: a queue problem must not fail the user's request."""
    try:
        deps.get_sqs().send_message(
            QueueUrl=os.environ["EVENT_QUEUE_URL"],
            MessageBody=json.dumps(build_event(event_type, ticket)),
        )
    except Exception:  # noqa: BLE001 - logged without the payload
        log.exception("could not publish %s", event_type)
