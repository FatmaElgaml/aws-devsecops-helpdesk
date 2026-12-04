#!/usr/bin/env python3
"""Try the whole application on your laptop: web page + real API code, no AWS, no Docker.

    python scripts/local_server.py          then open http://localhost:8080

The page is web/ and the API calls run the real Lambda handlers against in-memory fakes, so rules,
validation and permissions behave exactly like the deployed system. Sign-in is replaced by a
"pick a person" screen (practice mode only). Data is lost when you stop the server.
"""
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "functions"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.update(EVENT_QUEUE_URL="https://sqs.local/queue", BUCKET_NAME="local-bucket", TABLE_NAME="local-table")

from attachments import app as attachments  # noqa: E402
from comments import app as comments  # noqa: E402
from fakes import FakeS3, FakeSqs, InMemoryRepo  # noqa: E402
from shared import deps  # noqa: E402
from shared.constants import CLEAN_TAG_KEY, CLEAN_TAG_VALUE  # noqa: E402
from tickets import app as tickets  # noqa: E402

WEB = os.path.join(ROOT, "web")
PORT = int(os.environ.get("PORT", "8080"))
UUID = r"([0-9a-fA-F-]{36})"
ROUTES = [  # method, path regex, handler, API Gateway resource, path parameter names
    ("POST", r"^/tickets$", tickets, "/tickets", ()),
    ("GET", r"^/tickets$", tickets, "/tickets", ()),
    ("GET", rf"^/tickets/{UUID}$", tickets, "/tickets/{id}", ("id",)),
    ("PATCH", rf"^/tickets/{UUID}$", tickets, "/tickets/{id}", ("id",)),
    ("POST", rf"^/tickets/{UUID}/comments$", comments, "/tickets/{id}/comments", ("id",)),
    ("POST", rf"^/tickets/{UUID}/attachments$", attachments, "/tickets/{id}/attachments", ("id",)),
    ("GET", rf"^/tickets/{UUID}/attachments/{UUID}$", attachments, "/tickets/{id}/attachments/{fileId}", ("id", "fileId")),
]


class LocalS3(FakeS3):
    """Same behaviour as the test fake, but the 'pre-signed' links point back at this server."""

    def generate_presigned_post(self, **kwargs):
        self.posts.append(kwargs)
        return {"url": "/_local_s3", "fields": dict(kwargs["Fields"], key=kwargs["Key"])}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return "/_local_s3/download"


repo, sqs, s3 = InMemoryRepo(), FakeSqs(), LocalS3()
deps.set_overrides(repo=repo, sqs=sqs, s3=s3)


def claims_from_token(token):
    import base64
    try:
        part = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return {k: data[k] for k in ("sub", "email", "cognito:groups", "custom:queue") if k in data}
    except Exception:  # noqa: BLE001
        return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("  " + (fmt % args) + "\n")

    def _send(self, status, body, ctype="application/json"):
        raw = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _api(self, method):
        path, _, query = self.path[4:].partition("?")
        for m, rx, handler, resource, names in ROUTES:
            hit = re.match(rx, path)
            if m == method and hit:
                claims = claims_from_token(self.headers.get("Authorization", ""))
                if claims is None:
                    return self._send(401, json.dumps({"message": "Unauthorized"}))
                raw = self._body().decode() or None
                event = {
                    "httpMethod": method, "resource": resource,
                    "pathParameters": dict(zip(names, hit.groups())) or None,
                    "queryStringParameters": dict(p.split("=", 1) for p in query.split("&") if "=" in p) or None,
                    "body": raw, "requestContext": {"requestId": "local", "authorizer": {"claims": claims}},
                }
                resp = handler.lambda_handler(event, None)
                return self._send(resp["statusCode"], resp["body"])
        self._send(404, json.dumps({"message": "Not found"}))

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        if self.path.startswith("/_local_s3/download"):
            return self._send(200, "Demo file. Practice mode keeps no real file contents.", "text/plain")
        name = self.path.split("?")[0].strip("/") or "index.html"
        if name == "config.js":
            return self._send(200, 'window.HELPDESK_CONFIG = {apiBase: "/api", devMode: true};', "application/javascript")
        full = os.path.normpath(os.path.join(WEB, name))
        if not full.startswith(WEB + os.sep) or not os.path.isfile(full):
            return self._send(404, "Not found", "text/plain")
        data = open(full, "rb").read()
        ctype = {"html": "text/html", "js": "application/javascript", "css": "text/css"}.get(name.rsplit(".", 1)[-1], "text/plain")
        if name == "index.html":  # practice mode talks to this same server, so allow 'self'
            data = data.replace(b"connect-src https:", b"connect-src 'self' https:")
        self._send(200, data, ctype)

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self._api("POST")
        if self.path == "/_local_s3":  # stands in for the S3 upload: mark the file as scanned and clean
            m = re.search(rb'name="key"\r\n\r\n(.+?)\r\n', self._body())
            if m:
                s3.tags[m.group(1).decode()] = [{"Key": CLEAN_TAG_KEY, "Value": CLEAN_TAG_VALUE}]
            return self._send(204, b"", "text/plain")
        self._send(404, "Not found", "text/plain")

    def do_PATCH(self):
        if self.path.startswith("/api/"):
            return self._api("PATCH")
        self._send(404, "Not found", "text/plain")


if __name__ == "__main__":
    print(f"Helpdesk practice mode: open http://localhost:{PORT}  (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()