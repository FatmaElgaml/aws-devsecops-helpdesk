import json
import sys
import os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "worker"))
import worker  # noqa: E402

GOOD = {
    "eventId": "3f1c2a9e-5b7d-4c1e-9a0f-2d6b8e4c7a11",
    "type": "TICKET_UPDATED",
    "ticketId": "8a2e6c4b-1f3d-4e5a-b7c9-0d1e2f3a4b5c",
    "queue": "NETWORK",
    "status": "RESOLVED",
    "ownerEmail": "employee@example.com",
    "at": "2026-11-27T10:15:00Z",
}


class FakeSes:
    def __init__(self):
        self.sent = []

    def send_email(self, **kw):
        self.sent.append(kw)


@pytest.fixture(autouse=True)
def clean_seen():
    worker._seen.clear()


def test_message_text_has_ids_and_status_only():
    text = worker.build_text(worker.parse_event(json.dumps(GOOD)))
    assert "8a2e6c4b" in text and "RESOLVED" in text
    assert "@" not in text


def test_email_is_sent_and_duplicates_are_ignored(monkeypatch):
    ses = FakeSes()
    chats = []
    monkeypatch.setattr(worker, "send_chat", lambda url, text: chats.append(text))
    worker.handle(json.dumps(GOOD), ses, "noreply@example.com", "https://hooks.test/x")
    worker.handle(json.dumps(GOOD), ses, "noreply@example.com", "https://hooks.test/x")  # same eventId
    assert len(ses.sent) == 1 and len(chats) == 1
    assert ses.sent[0]["Destination"]["ToAddresses"] == ["employee@example.com"]


@pytest.mark.parametrize("bad", [
    "not json",
    json.dumps({"hello": "world"}),
    json.dumps(dict(GOOD, type="DELETE_ALL")),
    json.dumps(dict(GOOD, queue="FINANCE")),
    json.dumps(dict(GOOD, ticketId="x")),
    json.dumps(dict(GOOD, ownerEmail="not-an-email")),
])
def test_malformed_messages_raise_so_they_retry_then_dead_letter(bad):
    with pytest.raises(ValueError):
        worker.parse_event(bad)


def test_webhook_must_be_https():
    with pytest.raises(ValueError):
        worker.send_chat("http://insecure.test/hook", "hi")
    worker.send_chat("", "hi")  # no webhook configured: skipped (cut-list option)
