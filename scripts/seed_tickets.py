#!/usr/bin/env python3
"""Create synthetic demo tickets through the API (stdlib only).

Usage:
    API_URL=https://xxxx.execute-api.<region>.amazonaws.com/prod \
    EMPLOYEE_TOKEN=<ID token of an Employees user> python3 scripts/seed_tickets.py 10

Only synthetic data. Never put real personal, card or health data in the system (PR-01).
"""
import json
import os
import random
import sys
import urllib.request

API = os.environ["API_URL"].rstrip("/")
TOKEN = os.environ["EMPLOYEE_TOKEN"]

SAMPLES = [
    ("HARDWARE", "Laptop will not boot", "Black screen after the latest update."),
    ("HARDWARE", "Monitor flickers", "Second monitor flickers every few minutes."),
    ("SOFTWARE", "Cannot install the VPN client", "Installer stops at 80 percent."),
    ("SOFTWARE", "Office licence expired", "Word shows an activation banner."),
    ("NETWORK", "Wi-Fi drops in meeting room 2", "Disconnects roughly every ten minutes."),
    ("NETWORK", "Shared drive is slow", "Opening a folder takes about a minute."),
    ("ACCESS", "Reset my password", "I forgot my password after the holiday."),
    ("ACCESS", "Need access to the finance share", "My manager approved it by e-mail."),
]


def post(body):
    request = urllib.request.Request(
        f"{API}/tickets", data=json.dumps(body).encode(),
        headers={"Authorization": TOKEN, "Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.status, json.loads(response.read())


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    for i in range(count):
        queue, title, description = random.choice(SAMPLES)
        status, body = post({"title": title, "description": description, "queue": queue,
                             "priority": random.choice(["LOW", "MEDIUM", "HIGH", "URGENT"])})
        print(i + 1, status, body.get("ticketId"))


if __name__ == "__main__":
    main()
