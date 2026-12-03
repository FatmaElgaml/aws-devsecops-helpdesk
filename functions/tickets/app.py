"""tickets function: POST/GET /tickets, GET/PATCH /tickets/{id}  (UC-02, UC-03, UC-04, UC-08, UC-09, UC-10)."""
from shared import audit, deps, events, models, rules, validation
from shared.auth import can_view
from shared.constants import ADMIN, AGENT, EMPLOYEE, PAGE_SIZE, QUEUES, RESOLVED, STATUSES
from shared.errors import BadRequest, Forbidden, NotFound
from shared.http import decode_token, encode_token, parse_body, path_id, query_params, run


def lambda_handler(event, context):
    return run(event, context, route)


def route(event, user, rid):
    key = (event.get("httpMethod"), event.get("resource"))
    if key == ("POST", "/tickets"):
        return create_ticket(event, user, rid)
    if key == ("GET", "/tickets"):
        return list_tickets(event, user, rid)
    if key == ("GET", "/tickets/{id}"):
        return get_ticket(event, user, rid)
    if key == ("PATCH", "/tickets/{id}"):
        return patch_ticket(event, user, rid)
    raise NotFound("Not found")


def create_ticket(event, user, rid):
    if user.role != EMPLOYEE:
        raise Forbidden("Only employees can create tickets")
    data = validation.validate_ticket_create(parse_body(event))
    now = models.now_dt()
    ticket = models.new_ticket_item(user, data, now)
    audit_event = models.audit_item(user.sub, "TICKET_CREATE", ticket["PK"], "allowed", rid, now)
    deps.get_repo().put_ticket(ticket, audit_event)
    events.publish("TICKET_CREATED", ticket)
    return 201, {"ticketId": ticket["ticketId"]}


def list_tickets(event, user, rid):
    params = query_params(event, {"status", "nextToken"})
    status = params.get("status")
    if status is not None and status not in STATUSES:
        raise BadRequest("status is invalid")
    start = decode_token(params["nextToken"]) if "nextToken" in params else None
    repo = deps.get_repo()
    role = user.role
    last = None

    if role == EMPLOYEE:  # AP2
        if start and start.get("GSI2PK") != f"OWNER#{user.sub}":
            raise BadRequest("nextToken is invalid")
        items, last = repo.query_owner(user.sub, status, PAGE_SIZE, start)
    elif role == AGENT:  # AP3
        if user.queue not in QUEUES:
            raise Forbidden("No queue assigned")
        if start and start.get("GSI1PK") != f"QUEUE#{user.queue}":
            raise BadRequest("nextToken is invalid")
        items, last = repo.query_queue(user.queue, status, PAGE_SIZE, start)
    elif role == ADMIN:  # AP4: one query per queue, never a table scan
        if start:
            raise BadRequest("nextToken is not supported for admins")
        merged = []
        for queue in QUEUES:
            page, _ = repo.query_queue(queue, status, PAGE_SIZE, None)
            merged.extend(page)
        merged.sort(key=lambda item: item["createdAt"], reverse=True)
        items = merged[:PAGE_SIZE]
    else:
        raise Forbidden("Action not allowed")

    body = {"tickets": [models.public_view(item) for item in items]}
    if last:
        body["nextToken"] = encode_token(last)
    return 200, body


def _load_visible(ticket_id, user, rid, action):
    meta, comments, files = deps.get_repo().get_ticket_bundle(ticket_id)
    if meta is None:
        raise NotFound("Ticket not found")
    if not can_view(user, meta):
        audit.record_denied(user, action, meta["PK"], rid, "not allowed to view")
        raise NotFound("Ticket not found")  # 404: same as a missing ticket (SR-02)
    return meta, comments, files


def get_ticket(event, user, rid):
    ticket_id = path_id(event, "id")
    meta, comments, files = _load_visible(ticket_id, user, rid, "TICKET_VIEW")
    body = models.public_view(meta)
    body["comments"] = [models.public_view(c) for c in comments]
    body["attachments"] = [models.public_view(f) for f in files]
    return 200, body


def patch_ticket(event, user, rid):
    ticket_id = path_id(event, "id")
    changes = validation.validate_patch(parse_body(event))
    meta, _, _ = deps.get_repo().get_ticket_bundle(ticket_id)
    if meta is None:
        raise NotFound("Ticket not found")
    now = models.now_dt()
    try:
        plan = rules.plan_patch(user, meta, changes, now)
    except (Forbidden, NotFound) as err:
        audit.record_denied(user, "TICKET_UPDATE", meta["PK"], rid, err.message)
        raise

    updates = {"updatedAt": models.to_iso(now)}
    new_status = plan.new_status or meta["status"]
    if plan.new_status:
        updates["status"] = plan.new_status
        updates["GSI1SK"] = models.gsi1_sk(plan.new_status, meta["createdAt"])
        if plan.new_status == RESOLVED:
            updates["resolvedAt"] = models.to_iso(now)
    if plan.new_assignee:
        updates["assigneeSub"] = plan.new_assignee

    audit_event = models.audit_item(user.sub, "TICKET_UPDATE", meta["PK"], "allowed", rid, now)
    deps.get_repo().update_ticket(ticket_id, meta["status"], updates, audit_event)  # 409 if it changed meanwhile

    updated = {**meta, **updates, "status": new_status}
    events.publish("TICKET_UPDATED", updated)
    return 200, models.public_view(updated)
