import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "functions"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ.setdefault("EVENT_QUEUE_URL", "https://sqs.test/queue")
os.environ.setdefault("BUCKET_NAME", "test-bucket")
os.environ.setdefault("TABLE_NAME", "test-table")

from fakes import FakeS3, FakeSqs, InMemoryRepo  # noqa: E402
from shared import deps  # noqa: E402


@pytest.fixture()
def env():
    class Env:
        repo = InMemoryRepo()
        sqs = FakeSqs()
        s3 = FakeS3()

    Env.repo, Env.sqs, Env.s3 = InMemoryRepo(), FakeSqs(), FakeS3()
    deps.set_overrides(repo=Env.repo, sqs=Env.sqs, s3=Env.s3)
    yield Env
    deps.clear_overrides()
