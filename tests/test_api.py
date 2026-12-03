"""Authorization and workflow tests (Section 5.3, SR-02/03/04, Section 2.8). Run without AWS."""
import json
import sys
from datetime import timedelta

from helpers import ADMIN, AGENT, EMPLOYEE, VALID_TICKET, call, claims, event

from attachments import app as attachments
from comments import app as comments
from shared import models
from tickets import app as tickets


def make_ticket(who, **overrides):
    status, body, _ = call(tickets, "POST", "/tickets", who, body=dict(VALID_TICKET, **overrides))
    assert status == 201
    return body["ticketId"]


def test_employee_creates_ticket_and_event_is_queued(env):
    emp = claims(EMPLOYEE)
    tid = make_ticket(emp)
    meta, _, _ = env.repo.get_ticket_bundle(tid)
    assert meta["status"] == "OPEN" and meta["ownerSub"] == emp["sub"]
    assert env.repo.audits[-1]["action"] == "TICKET_CREATE"
    msg = env.sqs.messages[-1]
    assert msg["type"] == "TICKET_CREATED" and msg["ticketId"] == tid
    assert "title" not in msg and "description" not in msg  # PR-01: IDs and status only


def test_agents_and_admins_cannot_create_tickets(env):
    for who in (claims(AGENT, "HARDWARE"), claims(ADMIN)):
        status, _, _ = call(tickets, "POST", "/tickets", who, body=VALID_TICKET)
        assert status == 403


def test_card_number_is_refused_and_nothing_is_stored(env):
    status, body, _ = call(tickets, "POST", "/tickets", claims(EMPLOYEE),
                           body=dict(VALID_TICKET, description="card 4111 1111 1111 1111"))
    assert status == 400 and not env.repo.items
    assert "4111" not in json.dumps(body)


def test_employee_sees_only_own_tickets(env):
    alice, bob = claims(EMPLOYEE), claims(EMPLOYEE)
    t_alice = make_ticket(alice)
    status, body, _ = call(tickets, "GET", "/tickets/{id}", bob, path={"id": t_alice})
    assert status == 404                      # looks the same as a missing ticket
    assert env.repo.audits[-1]["result"] == "denied"
    status, body, _ = call(tickets, "GET", "/tickets", bob)
    assert body["tickets"] == []
    status, body, _ = call(tickets, "GET", "/tickets", alice)
    assert [t["ticketId"] for t in body["tickets"]] == [t_alice]


def test_agent_sees_only_own_queue(env):
    t_hw = make_ticket(claims(EMPLOYEE), queue="HARDWARE")
    t_net = make_ticket(claims(EMPLOYEE), queue="NETWORK")
    hw_agent = claims(AGENT, "HARDWARE")
    status, body, _ = call(tickets, "GET", "/tickets", hw_agent)
    assert [t["ticketId"] for t in body["tickets"]] == [t_hw]
    assert call(tickets, "GET", "/tickets/{id}", hw_agent, path={"id": t_net})[0] == 404


def test_admin_sees_all_queues(env):
    make_ticket(claims(EMPLOYEE), queue="HARDWARE")
    make_ticket(claims(EMPLOYEE), queue="ACCESS")
    status, body, _ = call(tickets, "GET", "/tickets", claims(ADMIN))
    assert status == 200 and len(body["tickets"]) == 2


def test_user_without_group_or_with_two_groups_is_denied(env):
    tid = make_ticket(claims(EMPLOYEE))
    for who in (claims(""), claims("Employees Admins")):
        assert call(tickets, "GET", "/tickets", who)[0] == 403
        assert call(tickets, "GET", "/tickets/{id}", who, path={"id": tid})[0] == 404


def test_missing_claims_is_401(env):
    resp = tickets.lambda_handler({"httpMethod": "GET", "resource": "/tickets", "requestContext": {}}, None)
    assert resp["statusCode"] == 401


def test_malformed_id_is_404_and_bad_json_is_400(env):
    emp = claims(EMPLOYEE)
    assert call(tickets, "GET", "/tickets/{id}", emp, path={"id": "../../etc/passwd"})[0] == 404
    bad = event("POST", "/tickets", emp)
    bad["body"] = "{not json"
    assert tickets.lambda_handler(bad, None)["statusCode"] == 400


def test_responses_carry_security_headers(env):
    _, _, resp = call(tickets, "GET", "/tickets", claims(EMPLOYEE))
    h = resp["headers"]
    assert h["X-Content-Type-Options"] == "nosniff" and h["Cache-Control"] == "no-store"
    assert "Strict-Transport-Security" in h and h["Content-Type"] == "application/json"


def test_unexpected_error_returns_generic_500(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(env.repo, "query_owner", boom)
    status, body, _ = call(tickets, "GET", "/tickets", claims(EMPLOYEE))
    assert status == 500 and "secret" not in json.dumps(body) and body["requestId"] == "req-1"


# ----------------------------------------------------------------------------- workflow
def test_full_lifecycle_open_claim_resolve_close(env):
    emp, agent, admin = claims(EMPLOYEE), claims(AGENT, "SOFTWARE"), claims(ADMIN)
    tid = make_ticket(emp, queue="SOFTWARE")
    p = {"id": tid}
    s, body, _ = call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "IN_PROGRESS"}, path=p)
    assert s == 200 and body["assigneeSub"] == agent["sub"]
    s, body, _ = call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "RESOLVED"}, path=p)
    assert s == 200 and "resolvedAt" in body
    s, body, _ = call(tickets, "PATCH", "/tickets/{id}", emp, body={"status": "CLOSED"}, path=p)
    assert s == 200 and body["status"] == "CLOSED"
    assert call(tickets, "PATCH", "/tickets/{id}", admin, body={"status": "IN_PROGRESS"}, path=p)[0] == 400  # closed is final
    types = [m["type"] for m in env.sqs.messages]
    assert types == ["TICKET_CREATED", "TICKET_UPDATED", "TICKET_UPDATED", "TICKET_UPDATED"]


def test_agent_cannot_resolve_access_ticket_but_admin_can(env):
    """SR-04: password / MFA reset requests cannot be resolved on trust."""
    emp, agent, admin = claims(EMPLOYEE), claims(AGENT, "ACCESS"), claims(ADMIN)
    tid = make_ticket(emp, queue="ACCESS", title="Reset my MFA please")
    p = {"id": tid}
    assert call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "IN_PROGRESS"}, path=p)[0] == 200
    s, _, _ = call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "RESOLVED"}, path=p)
    assert s == 403
    assert env.repo.audits[-1]["result"] == "denied"
    assert call(tickets, "PATCH", "/tickets/{id}", admin, body={"status": "RESOLVED"}, path=p)[0] == 200


def test_employee_cannot_resolve_or_assign_or_touch_others(env):
    alice, bob = claims(EMPLOYEE), claims(EMPLOYEE)
    tid = make_ticket(alice)
    p = {"id": tid}
    assert call(tickets, "PATCH", "/tickets/{id}", alice, body={"status": "RESOLVED"}, path=p)[0] == 403
    assert call(tickets, "PATCH", "/tickets/{id}", alice, body={"assigneeSub": alice["sub"]}, path=p)[0] == 403
    assert call(tickets, "PATCH", "/tickets/{id}", bob, body={"status": "CLOSED"}, path=p)[0] == 404


def test_patch_rejects_extra_fields_and_bad_transitions(env):
    agent = claims(AGENT, "HARDWARE")
    tid = make_ticket(claims(EMPLOYEE))
    p = {"id": tid}
    assert call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "IN_PROGRESS", "queue": "NETWORK"}, path=p)[0] == 400
    assert call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "RESOLVED"}, path=p)[0] == 400  # OPEN -> RESOLVED


def test_only_the_assigned_agent_resolves(env):
    a1, a2 = claims(AGENT, "HARDWARE"), claims(AGENT, "HARDWARE")
    tid = make_ticket(claims(EMPLOYEE))
    p = {"id": tid}
    call(tickets, "PATCH", "/tickets/{id}", a1, body={"status": "IN_PROGRESS"}, path=p)
    assert call(tickets, "PATCH", "/tickets/{id}", a2, body={"status": "RESOLVED"}, path=p)[0] == 403


def test_reopen_allowed_within_7_days_only(env):
    emp, agent = claims(EMPLOYEE), claims(AGENT, "HARDWARE")
    tid = make_ticket(emp)
    p = {"id": tid}
    call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "IN_PROGRESS"}, path=p)
    call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "RESOLVED"}, path=p)
    assert call(tickets, "PATCH", "/tickets/{id}", emp, body={"status": "IN_PROGRESS"}, path=p)[0] == 200
    call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "RESOLVED"}, path=p)
    meta, _, _ = env.repo.get_ticket_bundle(tid)
    meta["resolvedAt"] = models.to_iso(models.now_dt() - timedelta(days=8))
    env.repo.items[(meta["PK"], "META")]["resolvedAt"] = meta["resolvedAt"]
    assert call(tickets, "PATCH", "/tickets/{id}", emp, body={"status": "IN_PROGRESS"}, path=p)[0] == 403


def test_concurrent_change_gives_409(env, monkeypatch):
    agent = claims(AGENT, "HARDWARE")
    tid = make_ticket(claims(EMPLOYEE))
    real = env.repo.get_ticket_bundle

    def stale(ticket_id):  # returns the ticket as it was, then someone else changes it
        out = real(ticket_id)
        env.repo.items[(f"TICKET#{ticket_id}", "META")]["status"] = "CLOSED"
        return out

    monkeypatch.setattr(env.repo, "get_ticket_bundle", stale)
    assert call(tickets, "PATCH", "/tickets/{id}", agent, body={"status": "IN_PROGRESS"}, path={"id": tid})[0] == 409


# ----------------------------------------------------------------------------- comments
def test_comments_follow_the_same_visibility_rules(env):
    alice, bob, agent = claims(EMPLOYEE), claims(EMPLOYEE), claims(AGENT, "HARDWARE")
    tid = make_ticket(alice)
    p = {"id": tid}
    assert call(comments, "POST", "/tickets/{id}/comments", alice, body={"body": "any news?"}, path=p)[0] == 201
    assert call(comments, "POST", "/tickets/{id}/comments", agent, body={"body": "looking"}, path=p)[0] == 201
    assert call(comments, "POST", "/tickets/{id}/comments", bob, body={"body": "hi"}, path=p)[0] == 404
    assert call(comments, "POST", "/tickets/{id}/comments", alice, body={"body": "x", "ticketId": "y"}, path=p)[0] == 400
    s, body, _ = call(tickets, "GET", "/tickets/{id}", alice, path=p)
    assert [c["body"] for c in body["comments"]] == ["any news?", "looking"]
    assert env.sqs.messages[-1]["type"] == "COMMENT_ADDED"


# ----------------------------------------------------------------------------- attachments
def test_upload_link_is_locked_down(env):
    emp = claims(EMPLOYEE)
    tid = make_ticket(emp)
    s, body, _ = call(attachments, "POST", "/tickets/{id}/attachments", emp, path={"id": tid},
                      body={"fileName": "screen.png", "contentType": "image/png", "size": 5000})
    assert s == 201
    kw = env.s3.posts[-1]
    assert kw["ExpiresIn"] == 300
    assert kw["Key"].startswith(f"attachments/{tid}/")
    assert {"Content-Type": "image/png"} in kw["Conditions"]
    assert ["content-length-range", 1, 10 * 1024 * 1024] in kw["Conditions"]


def test_har_files_and_admin_uploads_are_refused(env):
    emp = claims(EMPLOYEE)
    tid = make_ticket(emp)
    har = {"fileName": "trace.har", "contentType": "application/json", "size": 100}
    assert call(attachments, "POST", "/tickets/{id}/attachments", emp, path={"id": tid}, body=har)[0] == 400
    ok = {"fileName": "a.png", "contentType": "image/png", "size": 100}
    assert call(attachments, "POST", "/tickets/{id}/attachments", claims(ADMIN), path={"id": tid}, body=ok)[0] == 403
    assert call(attachments, "POST", "/tickets/{id}/attachments", claims(EMPLOYEE), path={"id": tid}, body=ok)[0] == 404


def test_at_most_five_files_per_ticket(env):
    emp = claims(EMPLOYEE)
    tid = make_ticket(emp)
    ok = {"fileName": "a.png", "contentType": "image/png", "size": 100}
    codes = [call(attachments, "POST", "/tickets/{id}/attachments", emp, path={"id": tid}, body=ok)[0] for _ in range(6)]
    assert codes == [201] * 5 + [400]


def test_download_only_when_scan_says_clean(env):
    emp = claims(EMPLOYEE)
    tid = make_ticket(emp)
    s, up, _ = call(attachments, "POST", "/tickets/{id}/attachments", emp, path={"id": tid},
                    body={"fileName": "a.pdf", "contentType": "application/pdf", "size": 100})
    path = {"id": tid, "fileId": up["fileId"]}
    key = env.s3.posts[-1]["Key"]
    dl = lambda who: call(attachments, "GET", "/tickets/{id}/attachments/{fileId}", who, path=path)  # noqa: E731

    assert dl(emp)[0] == 409                                               # not uploaded / not scanned yet
    env.s3.tags[key] = [{"Key": "GuardDutyMalwareScanStatus", "Value": "THREATS_FOUND"}]
    assert dl(emp)[0] == 409                                               # infected
    env.s3.tags[key] = [{"Key": "GuardDutyMalwareScanStatus", "Value": "NO_THREATS_FOUND"}]
    s, body, _ = dl(emp)
    assert s == 200 and "expires=300" in body["url"]
    assert dl(claims(ADMIN))[0] == 200                                     # admins can download
    assert dl(claims(EMPLOYEE))[0] == 404                                  # someone else cannot
