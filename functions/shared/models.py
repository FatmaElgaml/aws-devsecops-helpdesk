"""Item builders for the single DynamoDB table (Section 5.1)."""
import uuid
from datetime import datetime, timezone

from .constants import OPEN

_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"
INTERNAL_KEYS = ("PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK")


def now_dt():
    return datetime.now(timezone.utc)


def to_iso(dt):
    return dt.strftime(_FMT)


def parse_iso(text):
    return datetime.strptime(text, _FMT).replace(tzinfo=timezone.utc)


def new_id():
    return str(uuid.uuid4())


def public_view(item):
    """Strip table keys and the S3 key before sending an item to a client."""
    return {k: v for k, v in item.items() if k not in INTERNAL_KEYS and k != "key"}


def ticket_pk(ticket_id):
    return f"TICKET#{ticket_id}"


def gsi1_sk(status, created_at):
    return f"{status}#{created_at}"


def new_ticket_item(user, data, now):
    ticket_id = new_id()
    created = to_iso(now)
    return {
        "PK": ticket_pk(ticket_id),
        "SK": "META",
        "ticketId": ticket_id,
        "title": data["title"],
        "description": data["description"],
        "queue": data["queue"],
        "priority": data["priority"],
        "status": OPEN,
        "ownerSub": user.sub,
        "ownerEmail": user.email,
        "createdAt": created,
        "updatedAt": created,
        "GSI1PK": f"QUEUE#{data['queue']}",
        "GSI1SK": gsi1_sk(OPEN, created),
        "GSI2PK": f"OWNER#{user.sub}",
        "GSI2SK": created,
    }


def new_comment_item(ticket_id, user, body, now):
    created = to_iso(now)
    comment_id = new_id()
    return {
        "PK": ticket_pk(ticket_id),
        "SK": f"COMMENT#{created}#{comment_id}",
        "commentId": comment_id,
        "authorSub": user.sub,
        "body": body,
        "createdAt": created,
    }


def new_file_item(ticket_id, user, data, now):
    file_id = new_id()
    return {
        "PK": ticket_pk(ticket_id),
        "SK": f"FILE#{file_id}",
        "fileId": file_id,
        "fileName": data["fileName"],
        "contentType": data["contentType"],
        "size": data["size"],
        "key": f"attachments/{ticket_id}/{file_id}",
        "uploadedBy": user.sub,
        "createdAt": to_iso(now),
    }


def audit_item(actor_sub, action, resource, result, request_id, now, reason=None):
    """Add-only audit event. The IAM roles deny update/delete on AUDIT# items (SR-09)."""
    event_id = new_id()
    ts = to_iso(now)
    item = {
        "PK": f"AUDIT#{ts[:10]}",
        "SK": f"{ts}#{event_id}",
        "eventId": event_id,
        "actor": actor_sub,
        "action": action,
        "resource": resource,
        "result": result,
        "requestId": request_id,
        "at": ts,
    }
    if reason:
        item["reason"] = reason
    return item
