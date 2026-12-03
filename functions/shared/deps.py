"""Lazy AWS clients. Tests replace them with fakes through set_overrides()."""
import os

_overrides = {}
_cache = {}


def set_overrides(**kwargs):
    _overrides.update(kwargs)


def clear_overrides():
    _overrides.clear()
    _cache.clear()


def get_repo():
    if "repo" in _overrides:
        return _overrides["repo"]
    if "repo" not in _cache:
        from .db import DynamoRepo

        _cache["repo"] = DynamoRepo(os.environ["TABLE_NAME"])
    return _cache["repo"]


def get_sqs():
    if "sqs" in _overrides:
        return _overrides["sqs"]
    if "sqs" not in _cache:
        import boto3

        _cache["sqs"] = boto3.client("sqs")
    return _cache["sqs"]


def get_s3():
    if "s3" in _overrides:
        return _overrides["s3"]
    if "s3" not in _cache:
        import boto3
        from botocore.config import Config

        # Signature V4 is required for KMS-encrypted objects and for pre-signed POST policies.
        _cache["s3"] = boto3.client(
            "s3",
            region_name=os.environ.get("AWS_REGION"),
            config=Config(signature_version="s3v4"),
        )
    return _cache["s3"]
