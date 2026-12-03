"""In-memory stand-ins for DynamoDB, SQS and S3, so the business rules are tested without AWS."""
import json
from copy import deepcopy

from shared.errors import Conflict


class InMemoryRepo:
    def __init__(self):
        self.items = {}  # (PK, SK) -> item
        self.audits = []

    def _store(self, item):
        self.items[(item["PK"], item["SK"])] = deepcopy(item)

    def put_ticket(self, ticket, audit):
        self._store(ticket)
        self.audits.append(audit)

    def add_comment(self, comment, audit):
        self._store(comment)
        self.audits.append(audit)

    def add_file(self, file_item, audit):
        self._store(file_item)
        self.audits.append(audit)

    def put_audit(self, audit):
        self.audits.append(audit)

    def update_ticket(self, ticket_id, expected_status, updates, audit):
        item = self.items[(f"TICKET#{ticket_id}", "META")]
        if item["status"] != expected_status:
            raise Conflict("The ticket changed in the meantime")
        item.update(updates)
        self.audits.append(audit)

    def get_ticket_bundle(self, ticket_id):
        pk = f"TICKET#{ticket_id}"
        meta = self.items.get((pk, "META"))
        comments = sorted((deepcopy(v) for (p, s), v in self.items.items() if p == pk and s.startswith("COMMENT#")), key=lambda i: i["SK"])
        files = [deepcopy(v) for (p, s), v in self.items.items() if p == pk and s.startswith("FILE#")]
        return deepcopy(meta) if meta else None, comments, files

    def _tickets(self):
        return [v for (p, s), v in self.items.items() if s == "META"]

    def query_owner(self, sub, status, limit, start_key):
        rows = [t for t in self._tickets() if t["GSI2PK"] == f"OWNER#{sub}" and (not status or t["status"] == status)]
        rows.sort(key=lambda t: t["GSI2SK"], reverse=True)
        return [deepcopy(r) for r in rows[:limit]], None

    def query_queue(self, queue, status, limit, start_key):
        rows = [t for t in self._tickets() if t["GSI1PK"] == f"QUEUE#{queue}" and (not status or t["status"] == status)]
        rows.sort(key=lambda t: t["GSI1SK"], reverse=True)
        return [deepcopy(r) for r in rows[:limit]], None


class FakeSqs:
    def __init__(self):
        self.messages = []

    def send_message(self, QueueUrl, MessageBody):
        self.messages.append(json.loads(MessageBody))


class FakeS3:
    def __init__(self):
        self.tags = {}  # key -> TagSet
        self.posts = []

    def generate_presigned_post(self, **kwargs):
        self.posts.append(kwargs)
        return {"url": "https://s3.test/bucket", "fields": dict(kwargs["Fields"], key=kwargs["Key"])}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://s3.test/{Params['Key']}?expires={ExpiresIn}"

    def get_object_tagging(self, Bucket, Key):
        if Key not in self.tags:
            raise KeyError("NoSuchKey")
        return {"TagSet": self.tags[Key]}
