"""Notification worker (C6): reads ticket events from SQS, sends email and a team-chat message.

Runs as one ECS Fargate task with no inbound access. A message is deleted only after it was
handled; a failure leaves it on the queue, and after 3 attempts SQS moves it to the dead-letter
queue (RT-3). The chat webhook URL arrives through the task definition's `secrets` field
(Secrets Manager), never inside the image.
"""
import json
import logging
import os
import re
import signal
import time
import urllib.request
from collections import OrderedDict

log = logging.getLogger("worker")
logging.basicConfig(level=logging.INFO, format="%(message)s")

EVENT_TYPES = {"TICKET_CREATED": "New ticket", "TICKET_UPDATED": "Ticket updated", "COMMENT_ADDED": "New comment"}
REQUIRED = ("eventId", "type", "ticketId", "queue", "status", "ownerEmail", "at")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
QUEUES = {"HARDWARE", "SOFTWARE", "NETWORK", "ACCESS"}
STATUSES = {"OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"}

_running = True
_seen = OrderedDict()  # recent event IDs: makes processing idempotent
_SEEN_MAX = 1000


def _stop(signum, frame):
    global _running
    _running = False


def parse_event(body):
    """Validate a message. Raises ValueError for anything unexpected (the message will retry, then go to the DLQ)."""
    event = json.loads(body)
    if not isinstance(event, dict) or any(k not in event for k in REQUIRED):
        raise ValueError("missing fields")
    if event["type"] not in EVENT_TYPES:
        raise ValueError("unknown type")
    if event["queue"] not in QUEUES or event["status"] not in STATUSES:
        raise ValueError("bad queue or status")
    if not UUID_RE.match(str(event["ticketId"])) or not UUID_RE.match(str(event["eventId"])):
        raise ValueError("bad id")
    if event["ownerEmail"] and not EMAIL_RE.match(str(event["ownerEmail"])):
        raise ValueError("bad email")
    return event


def build_text(event):
    """Ticket ID and status only. No title or description (PR-01)."""
    return f"[{event['queue']}] {EVENT_TYPES[event['type']]}: ticket {event['ticketId'][:8]} is {event['status']}"


def send_chat(webhook_url, text):
    if not webhook_url:
        return
    if not webhook_url.startswith("https://"):
        raise ValueError("webhook must use https")
    # {"content"} works for Discord, {"text"} for Slack; each ignores the other key.
    payload = json.dumps({"content": text, "text": text}).encode()
    request = urllib.request.Request(webhook_url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:  # nosec B310 - https enforced above
        response.read()


def send_email(ses, sender, event, text):
    if not sender or not event["ownerEmail"]:
        return
    ses.send_email(
        Source=sender,
        Destination={"ToAddresses": [event["ownerEmail"]]},
        Message={"Subject": {"Data": f"IT Helpdesk: {EVENT_TYPES[event['type']]}"}, "Body": {"Text": {"Data": text}}},
    )


def handle(body, ses, sender, webhook_url):
    event = parse_event(body)
    if event["eventId"] in _seen:
        return
    text = build_text(event)
    send_chat(webhook_url, text)
    send_email(ses, sender, event, text)
    _seen[event["eventId"]] = True
    while len(_seen) > _SEEN_MAX:
        _seen.popitem(last=False)
    log.info(json.dumps({"msg": "sent", "eventId": event["eventId"], "type": event["type"]}))


def main():
    import boto3

    queue_url = os.environ["QUEUE_URL"]
    sender = os.environ.get("SENDER_EMAIL", "")
    webhook_url = os.environ.get("CHAT_WEBHOOK_URL", "")
    sqs = boto3.client("sqs")
    ses = boto3.client("ses")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info(json.dumps({"msg": "worker started"}))

    while _running:
        try:
            response = sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=20, VisibilityTimeout=60)
        except Exception:  # noqa: BLE001
            log.exception("receive failed")
            time.sleep(5)
            continue
        for message in response.get("Messages", []):
            try:
                handle(message["Body"], ses, sender, webhook_url)
            except Exception:  # noqa: BLE001 - leave it on the queue: retry, then dead-letter queue
                log.exception("message failed")
                continue
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
    log.info(json.dumps({"msg": "worker stopped"}))


if __name__ == "__main__":
    main()
