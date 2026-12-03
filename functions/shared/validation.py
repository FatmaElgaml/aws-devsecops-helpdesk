"""Input validation (SR-05, SR-14). Allowlist style: unknown fields are rejected.

Error messages name the field but never echo the value.
"""
import os
import re

from .constants import (
    ALLOWED_FILES, COMMENT_MAX, DESCRIPTION_MAX, MAX_FILE_BYTES, PRIORITIES, QUEUES,
    STATUSES, TITLE_MAX, TITLE_MIN,
)
from .errors import BadRequest

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")  # keeps \t \n \r
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def luhn_ok(digits):
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        flip = not flip
    return total % 10 == 0


def contains_card_number(text):
    """True if the text holds 13-19 digits (spaces/dashes allowed) that pass the Luhn check."""
    for match in _CARD_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            return True
    return False


def _only_fields(data, allowed):
    if not isinstance(data, dict):
        raise BadRequest("Body must be a JSON object")
    extra = set(data) - set(allowed)
    if extra:
        raise BadRequest("Unknown field in body")


def _text(data, field, min_len, max_len, required=True):
    if field not in data:
        if required:
            raise BadRequest(f"{field} is required")
        return None
    value = data[field]
    if not isinstance(value, str):
        raise BadRequest(f"{field} must be a string")
    value = value.strip()
    if not (min_len <= len(value) <= max_len):
        raise BadRequest(f"{field} length is out of range")
    if _CONTROL_RE.search(value):
        raise BadRequest(f"{field} contains invalid characters")
    return value


def validate_ticket_create(data):
    _only_fields(data, {"title", "description", "queue", "priority"})
    title = _text(data, "title", TITLE_MIN, TITLE_MAX)
    description = _text(data, "description", 1, DESCRIPTION_MAX)
    queue = data.get("queue")
    priority = data.get("priority")
    if queue not in QUEUES:
        raise BadRequest("queue is invalid")
    if priority not in PRIORITIES:
        raise BadRequest("priority is invalid")
    if contains_card_number(title) or contains_card_number(description):
        raise BadRequest("Remove payment card numbers from the text")
    return {"title": title, "description": description, "queue": queue, "priority": priority}


def validate_comment(data):
    _only_fields(data, {"body"})
    body = _text(data, "body", 1, COMMENT_MAX)
    if contains_card_number(body):
        raise BadRequest("Remove payment card numbers from the text")
    return {"body": body}


def validate_patch(data):
    _only_fields(data, {"status", "assigneeSub"})
    out = {}
    if "status" in data:
        if data["status"] not in STATUSES:
            raise BadRequest("status is invalid")
        out["status"] = data["status"]
    if "assigneeSub" in data:
        value = data["assigneeSub"]
        if not isinstance(value, str) or not UUID_RE.match(value):
            raise BadRequest("assigneeSub is invalid")
        out["assigneeSub"] = value.lower()
    if not out:
        raise BadRequest("Nothing to change")
    return out


def validate_attachment(data):
    _only_fields(data, {"fileName", "contentType", "size"})
    name = _text(data, "fileName", 1, 100)
    if any(c in name for c in ("/", "\\")) or ".." in name:
        raise BadRequest("fileName is invalid")
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_FILES:  # includes .har
        raise BadRequest("File type is not allowed")
    content_type = data.get("contentType")
    if content_type not in ALLOWED_FILES[ext]:
        raise BadRequest("contentType does not match the file type")
    size = data.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or not (1 <= size <= MAX_FILE_BYTES):
        raise BadRequest("size is out of range")
    return {"fileName": name, "contentType": content_type, "size": size}
