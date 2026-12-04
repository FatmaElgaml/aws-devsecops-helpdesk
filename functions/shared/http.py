"""HTTP plumbing shared by the three handlers: parsing, responses, error mapping, logging."""
import base64
import json
import logging
import os
from decimal import Decimal

from .auth import user_from_event
from .constants import MAX_BODY_BYTES
from .errors import ApiError, BadRequest, NotFound
from .validation import UUID_RE

log = logging.getLogger()
log.setLevel(logging.INFO)

SECURITY_HEADERS = {
    "Content-Type": "application/json",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


def _json_default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    raise TypeError("not serialisable")


def _headers():
    """Security headers, plus CORS for the one configured web origin (never '*')."""
    origin = os.environ.get("ALLOWED_ORIGIN")
    if not origin:
        return SECURITY_HEADERS
    return {**SECURITY_HEADERS, "Access-Control-Allow-Origin": origin, "Vary": "Origin"}


def respond(status, body):
    return {"statusCode": status, "headers": _headers(), "body": json.dumps(body, default=_json_default)}


def parse_body(event):
    raw = event.get("body")
    if raw is None or raw == "":
        raise BadRequest("Body is required")
    if event.get("isBase64Encoded"):
        raise BadRequest("Body must be JSON text")
    if len(raw.encode("utf-8")) > MAX_BODY_BYTES:
        raise BadRequest("Body is too large")
    try:
        data = json.loads(raw)
    except ValueError:
        raise BadRequest("Body is not valid JSON") from None
    if not isinstance(data, dict):
        raise BadRequest("Body must be a JSON object")
    return data


def path_id(event, name):
    """A malformed ID looks exactly like a missing ticket: 404."""
    value = (event.get("pathParameters") or {}).get(name)
    if not value or not UUID_RE.match(value):
        raise NotFound("Not found")
    return value.lower()


def query_params(event, allowed):
    params = event.get("queryStringParameters") or {}
    if set(params) - set(allowed):
        raise BadRequest("Unknown query parameter")
    return params


def encode_token(key):
    return base64.urlsafe_b64encode(json.dumps(key).encode()).decode()


def decode_token(token):
    try:
        key = json.loads(base64.urlsafe_b64decode(token.encode()))
    except Exception:  # noqa: BLE001
        raise BadRequest("nextToken is invalid") from None
    if not isinstance(key, dict) or not all(isinstance(v, str) for v in key.values()):
        raise BadRequest("nextToken is invalid")
    return key


def run(event, context, route):
    """Authenticate from claims, call route(event, user, request_id) -> (status, body), map errors."""
    rid = getattr(context, "aws_request_id", None) or (event.get("requestContext") or {}).get("requestId") or "unknown"
    sub = None
    try:
        user = user_from_event(event)
        sub = user.sub
        status, body = route(event, user, rid)
    except ApiError as err:
        status, body = err.status, {"message": err.message, "requestId": rid}
    except Exception:  # noqa: BLE001
        log.exception("unhandled error")  # details go to the logs, never to the caller (SR-15)
        status, body = 500, {"message": "Internal error", "requestId": rid}
    # Structured log line: request ID, route, status, user ID. Never tokens or bodies (NFR logging).
    log.info(json.dumps({
        "requestId": rid,
        "method": event.get("httpMethod"),
        "resource": event.get("resource"),
        "status": status,
        "sub": sub,
    }))
    return respond(status, body)