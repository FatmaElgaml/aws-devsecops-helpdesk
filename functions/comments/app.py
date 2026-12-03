"""comments function: POST /tickets/{id}/comments  (UC-05)."""
from shared import audit, deps, events, models, validation
from shared.auth import can_view
from shared.errors import NotFound
from shared.http import parse_body, path_id, run


def lambda_handler(event, context):
    return run(event, context, route)


def route(event, user, rid):
    if (event.get("httpMethod"), event.get("resource")) != ("POST", "/tickets/{id}/comments"):
        raise NotFound("Not found")
    ticket_id = path_id(event, "id")
    data = validation.validate_comment(parse_body(event))

    meta, _, _ = deps.get_repo().get_ticket_bundle(ticket_id)
    if meta is None:
        raise NotFound("Ticket not found")
    if not can_view(user, meta):
        audit.record_denied(user, "COMMENT_ADD", meta["PK"], rid, "not allowed to view")
        raise NotFound("Ticket not found")

    now = models.now_dt()
    comment = models.new_comment_item(ticket_id, user, data["body"], now)
    audit_event = models.audit_item(user.sub, "COMMENT_ADD", meta["PK"], "allowed", rid, now)
    deps.get_repo().add_comment(comment, audit_event)
    events.publish("COMMENT_ADDED", meta)
    return 201, {"commentId": comment["commentId"]}
