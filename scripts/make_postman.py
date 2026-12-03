#!/usr/bin/env python3
"""Generate postman/helpdesk.postman_collection.json - the API security test suite (Brief Week 2).

Usage: python3 scripts/make_postman.py
In Postman set the collection variables: baseUrl, employeeToken, employee2Token, agentHwToken,
agentAccToken, adminToken (all Cognito ID tokens). Run the folders in order with the Collection Runner.
"""
import json
import os

CARD = "4111 1111 1111 1111"  # standard test number, fails nothing real
items = []


def req(folder, name, method, path, token, body=None, expect=200, save=None, extra_tests=None):
    tests = [f"pm.test('status is {expect}', () => pm.response.to.have.status({expect}));"]
    if save:
        tests.append(f"if (pm.response.code < 300) pm.collectionVariables.set('{save[0]}', pm.response.json()['{save[1]}']);")
    tests += extra_tests or []
    r = {
        "name": name,
        "event": [{"listen": "test", "script": {"type": "text/javascript", "exec": tests}}],
        "request": {
            "method": method,
            "header": ([{"key": "Authorization", "value": "{{%s}}" % token}] if token else []) + [{"key": "Content-Type", "value": "application/json"}],
            "url": {"raw": "{{baseUrl}}" + path, "host": ["{{baseUrl}}"], "path": [p for p in path.strip("/").split("/")]},
        },
    }
    if body is not None:
        r["request"]["body"] = {"mode": "raw", "raw": body if isinstance(body, str) else json.dumps(body, indent=2)}
    for f in items:
        if f["name"] == folder:
            f["item"].append(r)
            return
    items.append({"name": folder, "item": [r]})


GOOD = {"title": "Laptop will not boot", "description": "Black screen after update", "queue": "HARDWARE", "priority": "HIGH"}
F1, F2, F3, F4, F5 = "1 Authentication", "2 Authorization (object level)", "3 Input validation and injection", "4 Workflow rules", "5 Attachments"

req(F1, "No token -> 401", "GET", "/tickets", None, 401)
req(F1, "Garbage token -> 401", "GET", "/tickets", "badToken", 401)

req(F2, "Employee creates ticket", "POST", "/tickets", "employeeToken", GOOD, 201, save=("ticketId", "ticketId"))
req(F2, "Owner reads own ticket", "GET", "/tickets/{{ticketId}}", "employeeToken", None, 200)
req(F2, "Other employee reads it -> 404 (not 403)", "GET", "/tickets/{{ticketId}}", "employee2Token", None, 404)
req(F2, "Agent of another queue reads it -> 404", "GET", "/tickets/{{ticketId}}", "agentAccToken", None, 404)
req(F2, "Agent of the same queue reads it", "GET", "/tickets/{{ticketId}}", "agentHwToken", None, 200)
req(F2, "Admin reads it", "GET", "/tickets/{{ticketId}}", "adminToken", None, 200)
req(F2, "Agent cannot create tickets -> 403", "POST", "/tickets", "agentHwToken", GOOD, 403)
req(F2, "Other employee comments -> 404", "POST", "/tickets/{{ticketId}}/comments", "employee2Token", {"body": "hi"}, 404)
req(F2, "Employee cannot assign or resolve -> 403", "PATCH", "/tickets/{{ticketId}}", "employeeToken", {"status": "RESOLVED"}, 403)

req(F3, "Missing fields -> 400", "POST", "/tickets", "employeeToken", {"title": "only a title"}, 400)
req(F3, "Unknown field (mass assignment) -> 400", "POST", "/tickets", "employeeToken", dict(GOOD, ownerSub="someone-else"), 400)
req(F3, "SQL injection text is not echoed back", "POST", "/tickets", "employeeToken", dict(GOOD, queue="'; DROP TABLE tickets;--"), 400,
    extra_tests=["pm.test('input not echoed', () => pm.expect(pm.response.text()).to.not.include('DROP TABLE'));"])
req(F3, "Oversized description -> 400", "POST", "/tickets", "employeeToken", dict(GOOD, description="A" * 4001), 400)
req(F3, "Card number in text -> 400 (nothing stored)", "POST", "/tickets", "employeeToken", dict(GOOD, description="my card is " + CARD), 400,
    extra_tests=["pm.test('card not echoed', () => pm.expect(pm.response.text()).to.not.include('4111'));"])
req(F3, "Malformed JSON -> 400", "POST", "/tickets", "employeeToken", "{not json", 400)
req(F3, "Malformed ticket ID -> 404", "GET", "/tickets/not-a-uuid", "employeeToken", None, 404)

req(F4, "Agent claims the ticket", "PATCH", "/tickets/{{ticketId}}", "agentHwToken", {"status": "IN_PROGRESS"}, 200)
req(F4, "Illegal field in PATCH -> 400", "PATCH", "/tickets/{{ticketId}}", "agentHwToken", {"queue": "NETWORK"}, 400)
req(F4, "Agent resolves", "PATCH", "/tickets/{{ticketId}}", "agentHwToken", {"status": "RESOLVED"}, 200)
req(F4, "Owner closes", "PATCH", "/tickets/{{ticketId}}", "employeeToken", {"status": "CLOSED"}, 200)
req(F4, "Closed is final -> 400", "PATCH", "/tickets/{{ticketId}}", "adminToken", {"status": "IN_PROGRESS"}, 400)
req(F4, "ACCESS ticket (password reset)", "POST", "/tickets", "employeeToken",
    {"title": "Reset my MFA please", "description": "Lost my phone", "queue": "ACCESS", "priority": "HIGH"}, 201, save=("accessTicketId", "ticketId"))
req(F4, "ACCESS agent claims it", "PATCH", "/tickets/{{accessTicketId}}", "agentAccToken", {"status": "IN_PROGRESS"}, 200)
req(F4, "ACCESS agent CANNOT resolve -> 403 (SR-04)", "PATCH", "/tickets/{{accessTicketId}}", "agentAccToken", {"status": "RESOLVED"}, 403)
req(F4, "Admin resolves the ACCESS ticket", "PATCH", "/tickets/{{accessTicketId}}", "adminToken", {"status": "RESOLVED"}, 200)

req(F5, "HAR file refused -> 400 (SR-06)", "POST", "/tickets/{{accessTicketId}}/attachments", "employeeToken",
    {"fileName": "trace.har", "contentType": "application/json", "size": 100}, 400)
req(F5, "Executable refused -> 400", "POST", "/tickets/{{accessTicketId}}/attachments", "employeeToken",
    {"fileName": "run.exe", "contentType": "application/octet-stream", "size": 100}, 400)
req(F5, "Too large -> 400", "POST", "/tickets/{{accessTicketId}}/attachments", "employeeToken",
    {"fileName": "big.pdf", "contentType": "application/pdf", "size": 10485761}, 400)
req(F5, "Admin cannot upload -> 403", "POST", "/tickets/{{accessTicketId}}/attachments", "adminToken",
    {"fileName": "a.png", "contentType": "image/png", "size": 100}, 403)
req(F5, "Valid upload request returns a locked pre-signed POST", "POST", "/tickets/{{accessTicketId}}/attachments", "employeeToken",
    {"fileName": "screenshot.png", "contentType": "image/png", "size": 5000}, 201, save=("fileId", "fileId"),
    extra_tests=["pm.test('has upload url and fields', () => { const u = pm.response.json().upload; pm.expect(u.url).to.be.a('string'); pm.expect(u.fields).to.be.an('object'); });"])
req(F5, "Download before the scan finished -> 409", "GET", "/tickets/{{accessTicketId}}/attachments/{{fileId}}", "employeeToken", None, 409)

collection = {
    "info": {"name": "p5-helpdesk API security tests", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
    "variable": [{"key": k, "value": ""} for k in ("baseUrl", "employeeToken", "employee2Token", "agentHwToken", "agentAccToken", "adminToken", "badToken", "ticketId", "accessTicketId", "fileId")],
    "item": items,
}
collection["variable"][6]["value"] = "not.a.real.token"

out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "postman", "helpdesk.postman_collection.json")
with open(out, "w") as fh:
    json.dump(collection, fh, indent=2)
print("wrote", out, "-", sum(len(f["item"]) for f in items), "requests")
