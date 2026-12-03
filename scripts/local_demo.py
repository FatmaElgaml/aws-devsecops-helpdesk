#!/usr/bin/env python3
"""Run the real Lambda handlers on your laptop against in-memory fakes. No AWS, no Docker.

    python3 scripts/local_demo.py

It walks through the main scenarios (create, visibility, workflow, validation, attachments) and
prints the HTTP status and body each call returns, so you can see the application's behaviour
before deploying anything. The code under test is exactly the code that runs in Lambda.
"""
import json
import os
import sys
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "functions"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.update(EVENT_QUEUE_URL="https://sqs.local/queue", BUCKET_NAME="local-bucket", TABLE_NAME="local-table")

from attachments import app as attachments  # noqa: E402
from comments import app as comments  # noqa: E402
from fakes import FakeS3, FakeSqs, InMemoryRepo  # noqa: E402
from shared import deps  # noqa: E402
from tickets import app as tickets  # noqa: E402

repo, sqs, s3 = InMemoryRepo(), FakeSqs(), FakeS3()
deps.set_overrides(repo=repo, sqs=sqs, s3=s3)


def user(name, group, queue=""):
    return {"name": name, "sub": str(uuid.uuid4()), "email": f"{name}@example.com", "cognito:groups": group, "custom:queue": queue}


alice, bob = user("alice", "Employees"), user("bob", "Employees")
hw_agent, acc_agent = user("hw-agent", "Agents", "HARDWARE"), user("acc-agent", "Agents", "ACCESS")
admin = user("admin", "Admins")


def call(handler, who, method, resource, body=None, path=None, query=None, label=""):
    event = {
        "httpMethod": method, "resource": resource, "pathParameters": path, "queryStringParameters": query,
        "body": json.dumps(body) if body is not None else None,
        "requestContext": {"requestId": "demo", "authorizer": {"claims": {k: v for k, v in who.items() if k != "name"}}},
    }
    resp = handler.lambda_handler(event, None)
    out = json.loads(resp["body"])
    shown = json.dumps(out)
    shown = shown if len(shown) < 150 else shown[:147] + "..."
    print(f"  {who['name']:<9} {method:<5} {resource:<34} -> {resp['statusCode']}  {shown}")
    return resp["statusCode"], out


def step(title):
    print(f"\n=== {title}")


step("1. An employee submits tickets")
_, t1 = call(tickets, alice, "POST", "/tickets", {"title": "Laptop will not boot", "description": "Black screen", "queue": "HARDWARE", "priority": "HIGH"})
_, t2 = call(tickets, alice, "POST", "/tickets", {"title": "Reset my MFA please", "description": "Lost my phone", "queue": "ACCESS", "priority": "HIGH"})
hw_id, acc_id = t1["ticketId"], t2["ticketId"]

step("2. Who can see what (SR-02: someone else's ticket looks like a missing one)")
call(tickets, alice, "GET", "/tickets/{id}", path={"id": hw_id})
call(tickets, bob, "GET", "/tickets/{id}", path={"id": hw_id})
call(tickets, hw_agent, "GET", "/tickets", query=None)
call(tickets, acc_agent, "GET", "/tickets/{id}", path={"id": hw_id})
call(tickets, admin, "GET", "/tickets")

step("3. Workflow: claim, resolve, close")
call(tickets, hw_agent, "PATCH", "/tickets/{id}", {"status": "IN_PROGRESS"}, {"id": hw_id})
call(tickets, hw_agent, "PATCH", "/tickets/{id}", {"status": "RESOLVED"}, {"id": hw_id})
call(tickets, alice, "PATCH", "/tickets/{id}", {"status": "CLOSED"}, {"id": hw_id})
call(tickets, admin, "PATCH", "/tickets/{id}", {"status": "IN_PROGRESS"}, {"id": hw_id})

step("4. SR-04: an agent cannot resolve an ACCESS ticket (MFA / password resets)")
call(tickets, acc_agent, "PATCH", "/tickets/{id}", {"status": "IN_PROGRESS"}, {"id": acc_id})
call(tickets, acc_agent, "PATCH", "/tickets/{id}", {"status": "RESOLVED"}, {"id": acc_id})
call(tickets, admin, "PATCH", "/tickets/{id}", {"status": "RESOLVED"}, {"id": acc_id})

step("5. Input validation (the error never echoes your input)")
call(tickets, alice, "POST", "/tickets", {"title": "Printer", "description": "x", "queue": "HARDWARE", "priority": "LOW"})
call(tickets, alice, "POST", "/tickets", {"title": "Printer jam", "description": "card 4111 1111 1111 1111", "queue": "HARDWARE", "priority": "LOW"})
call(tickets, alice, "POST", "/tickets", {"title": "Printer jam", "description": "x", "queue": "HARDWARE", "priority": "LOW", "ownerSub": "someone-else"})
call(tickets, hw_agent, "POST", "/tickets", {"title": "Agent ticket", "description": "x", "queue": "HARDWARE", "priority": "LOW"})

step("6. Comments")
call(comments, alice, "POST", "/tickets/{id}/comments", {"body": "Any news?"}, {"id": hw_id})
call(comments, bob, "POST", "/tickets/{id}/comments", {"body": "hello"}, {"id": hw_id})

step("7. Attachments: locked upload link, .har refused, download only after a clean scan")
_, up = call(attachments, alice, "POST", "/tickets/{id}/attachments", {"fileName": "screen.png", "contentType": "image/png", "size": 5000}, {"id": hw_id})
call(attachments, alice, "POST", "/tickets/{id}/attachments", {"fileName": "trace.har", "contentType": "application/json", "size": 100}, {"id": hw_id})
path = {"id": hw_id, "fileId": up["fileId"]}
key = s3.posts[-1]["Key"]
call(attachments, alice, "GET", "/tickets/{id}/attachments/{fileId}", path=path)
s3.tags[key] = [{"Key": "GuardDutyMalwareScanStatus", "Value": "THREATS_FOUND"}]
print("  (GuardDuty marks the file THREATS_FOUND)")
call(attachments, alice, "GET", "/tickets/{id}/attachments/{fileId}", path=path)
s3.tags[key] = [{"Key": "GuardDutyMalwareScanStatus", "Value": "NO_THREATS_FOUND"}]
print("  (GuardDuty marks the file NO_THREATS_FOUND)")
call(attachments, alice, "GET", "/tickets/{id}/attachments/{fileId}", path=path)

step("8. Behind the scenes")
print(f"  audit events written : {len(repo.audits)}  (denied: {sum(a['result'] == 'denied' for a in repo.audits)})")
print(f"  events sent to SQS   : {len(sqs.messages)}")
print("  sample SQS message   :", json.dumps(sqs.messages[0]))
print("  (note: no title or description in the message, IDs and status only)")
print("  upload conditions    :", s3.posts[0]["Conditions"], "expires", s3.posts[0]["ExpiresIn"], "s")
