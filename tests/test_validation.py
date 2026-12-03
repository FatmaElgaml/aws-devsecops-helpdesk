import pytest

from shared import validation
from shared.errors import BadRequest


def test_luhn_valid_card_is_detected():
    assert validation.contains_card_number("my card is 4111 1111 1111 1111 thanks")
    assert validation.contains_card_number("4111-1111-1111-1111")
    assert validation.contains_card_number("4111111111111111")


def test_non_card_numbers_are_allowed():
    assert not validation.contains_card_number("order 1234567890123 failed")  # fails Luhn
    assert not validation.contains_card_number("ticket 12345")
    assert not validation.contains_card_number("call +20 100 123 4567")


def test_ticket_rejects_unknown_fields_and_bad_values():
    good = {"title": "Printer is jammed", "description": "Paper stuck", "queue": "HARDWARE", "priority": "LOW"}
    assert validation.validate_ticket_create(good)["queue"] == "HARDWARE"
    for bad in (
        dict(good, extra="x"),
        dict(good, title="abc"),
        dict(good, queue="FINANCE"),
        dict(good, priority="NOW"),
        dict(good, description="x" * 4001),
        dict(good, title="bad\x00title"),
        dict(good, title=123),
    ):
        with pytest.raises(BadRequest):
            validation.validate_ticket_create(bad)


def test_error_message_never_echoes_input():
    with pytest.raises(BadRequest) as err:
        validation.validate_ticket_create({"title": "'; DROP TABLE users;--", "description": "d", "queue": "X", "priority": "LOW"})
    assert "DROP" not in err.value.message


def test_attachment_rules():
    ok = {"fileName": "screen.png", "contentType": "image/png", "size": 1000}
    assert validation.validate_attachment(ok)["fileName"] == "screen.png"
    for bad in (
        {"fileName": "session.har", "contentType": "application/json", "size": 10},  # HAR refused
        {"fileName": "run.exe", "contentType": "application/octet-stream", "size": 10},
        {"fileName": "a.png", "contentType": "application/pdf", "size": 10},          # type mismatch
        {"fileName": "a.png", "contentType": "image/png", "size": 10 * 1024 * 1024 + 1},
        {"fileName": "a.png", "contentType": "image/png", "size": 0},
        {"fileName": "a.png", "contentType": "image/png", "size": True},
        {"fileName": "../a.png", "contentType": "image/png", "size": 5},
    ):
        with pytest.raises(BadRequest):
            validation.validate_attachment(bad)


def test_patch_only_allows_status_and_assignee():
    assert validation.validate_patch({"status": "RESOLVED"}) == {"status": "RESOLVED"}
    for bad in ({}, {"status": "DONE"}, {"queue": "NETWORK"}, {"assigneeSub": "not-a-uuid"}):
        with pytest.raises(BadRequest):
            validation.validate_patch(bad)
