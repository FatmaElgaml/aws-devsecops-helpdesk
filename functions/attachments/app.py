"""attachments function: upload and download links  (UC-06, UC-07).

The function never touches file bytes. It hands out short pre-signed URLs and checks the
GuardDuty scan tag before it lets anyone download (SR-06).
"""
import logging
import os

from shared import audit, deps, models, validation
from shared.auth import can_view
from shared.constants import (
    AGENT, CLEAN_TAG_KEY, CLEAN_TAG_VALUE, EMPLOYEE, MAX_FILES_PER_TICKET, MAX_FILE_BYTES,
    UPLOAD_URL_SECONDS,
)
from shared.errors import BadRequest, Conflict, Forbidden, NotFound
from shared.http import parse_body, path_id, run

log = logging.getLogger()


def lambda_handler(event, context):
    return run(event, context, route)


def route(event, user, rid):
    key = (event.get("httpMethod"), event.get("resource"))
    if key == ("POST", "/tickets/{id}/attachments"):
        return create_upload(event, user, rid)
    if key == ("GET", "/tickets/{id}/attachments/{fileId}"):
        return create_download(event, user, rid)
    raise NotFound("Not found")


def _load_visible(ticket_id, user, rid, action):
    meta, _, files = deps.get_repo().get_ticket_bundle(ticket_id)
    if meta is None:
        raise NotFound("Ticket not found")
    if not can_view(user, meta):
        audit.record_denied(user, action, meta["PK"], rid, "not allowed to view")
        raise NotFound("Ticket not found")
    return meta, files


def create_upload(event, user, rid):
    if user.role not in (EMPLOYEE, AGENT):
        raise Forbidden("Action not allowed")
    ticket_id = path_id(event, "id")
    data = validation.validate_attachment(parse_body(event))
    meta, files = _load_visible(ticket_id, user, rid, "FILE_UPLOAD")
    if len(files) >= MAX_FILES_PER_TICKET:
        raise BadRequest("Too many attachments on this ticket")

    now = models.now_dt()
    item = models.new_file_item(ticket_id, user, data, now)
    audit_event = models.audit_item(user.sub, "FILE_UPLOAD", meta["PK"], "allowed", rid, now)
    deps.get_repo().add_file(item, audit_event)

    # Pre-signed POST: 5 minutes, one object key, one content type, 1 byte to 10 MB.
    post = deps.get_s3().generate_presigned_post(
        Bucket=os.environ["BUCKET_NAME"],
        Key=item["key"],
        Fields={"Content-Type": data["contentType"]},
        Conditions=[{"Content-Type": data["contentType"]}, ["content-length-range", 1, MAX_FILE_BYTES]],
        ExpiresIn=UPLOAD_URL_SECONDS,
    )
    return 201, {"fileId": item["fileId"], "upload": post}


def _scan_status(key):
    """Return the GuardDuty tag value, or None if the object or tag is missing."""
    try:
        tags = deps.get_s3().get_object_tagging(Bucket=os.environ["BUCKET_NAME"], Key=key)["TagSet"]
    except Exception:  # noqa: BLE001 - object not uploaded yet, or not readable
        log.info("no tags for object")
        return None
    for tag in tags:
        if tag["Key"] == CLEAN_TAG_KEY:
            return tag["Value"]
    return None


def create_download(event, user, rid):
    ticket_id = path_id(event, "id")
    file_id = path_id(event, "fileId")
    meta, files = _load_visible(ticket_id, user, rid, "FILE_DOWNLOAD")
    record = next((f for f in files if f["fileId"] == file_id), None)
    if record is None:
        raise NotFound("File not found")
    if _scan_status(record["key"]) != CLEAN_TAG_VALUE:
        raise Conflict("The file is not available: it has not been scanned or is not clean")

    url = deps.get_s3().generate_presigned_url(
        "get_object",
        Params={
            "Bucket": os.environ["BUCKET_NAME"],
            "Key": record["key"],
            "ResponseContentDisposition": "attachment",
        },
        ExpiresIn=UPLOAD_URL_SECONDS,
    )
    return 200, {"url": url, "expiresInSeconds": UPLOAD_URL_SECONDS}
