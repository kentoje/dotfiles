"""GitLab webhook receiver Lambda for event-driven MR watching.

Verifies the X-Gitlab-Token header against AWS Secrets Manager, validates that
the project and event type are allowlisted, extracts the minimum metadata needed
to route and identify the affected MR, publishes synchronously to SNS (which
fans out to per-MR filtered SQS queues and the durable audit queue), and
acknowledges only after the publish succeeds.
"""

from __future__ import annotations

import base64
import hmac
import json
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any

SUPPORTED_EVENTS = frozenset({"Merge Request Hook", "Pipeline Hook", "Note Hook"})
SECRET_CACHE_TTL_SECONDS = 300

_secret_cache: dict[str, Any] = {"value": None, "fetched_at": 0.0}
_secrets_client = None
_sns_client = None


def _get_secrets_client():
    global _secrets_client
    if _secrets_client is None:
        import boto3

        _secrets_client = boto3.client("secretsmanager")
    return _secrets_client


def _get_sns_client():
    global _sns_client
    if _sns_client is None:
        import boto3

        _sns_client = boto3.client("sns")
    return _sns_client


def _get_webhook_secret(secret_arn: str) -> str:
    now = time.monotonic()
    if _secret_cache["value"] is not None and (now - _secret_cache["fetched_at"]) < SECRET_CACHE_TTL_SECONDS:
        return _secret_cache["value"]
    response = _get_secrets_client().get_secret_value(SecretId=secret_arn)
    secret_string = response.get("SecretString") or ""
    if not secret_string:
        raise RuntimeError("Webhook secret is empty")
    _secret_cache["value"] = secret_string
    _secret_cache["fetched_at"] = now
    return secret_string


def _allowed_projects() -> set[str]:
    raw = os.environ.get("ALLOWED_PROJECTS", "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _header(headers: dict[str, str], name: str) -> str:
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value or ""
    return ""


def _response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def extract_mr_event_metadata(
    event_type: str,
    payload: dict[str, Any],
    event_uuid: str,
    received_at: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Extract minimal MR routing metadata from a GitLab webhook payload.

    Returns (metadata, ignore_reason). When ignore_reason is set, the event is
    valid but does not correspond to a watchable MR event.
    """
    project = payload.get("project") or {}
    project_path = (project.get("path_with_namespace") or "").strip()
    project_id = project.get("id")
    attrs = payload.get("object_attributes") or {}
    mr_obj = payload.get("merge_request") or {}

    mr_iid: int | None = None
    source_branch: str | None = None
    head_sha: str | None = None
    action: str | None = None
    pipeline_id: int | None = None
    note_id: int | None = None

    if event_type == "Merge Request Hook":
        mr_iid = attrs.get("iid")
        source_branch = attrs.get("source_branch")
        head_sha = (attrs.get("last_commit") or {}).get("id")
        action = attrs.get("action")
    elif event_type == "Pipeline Hook":
        mr_iid = mr_obj.get("iid")
        source_branch = mr_obj.get("source_branch") or attrs.get("ref")
        head_sha = attrs.get("sha")
        action = attrs.get("status")
        pipeline_id = attrs.get("id")
        if mr_iid is None and not source_branch:
            return None, "pipeline_without_mr_or_branch"
        default_branch = project.get("default_branch")
        if mr_iid is None and default_branch and source_branch == default_branch:
            return None, "default_branch_pipeline"
    elif event_type == "Note Hook":
        if attrs.get("noteable_type") != "MergeRequest":
            return None, "non_mr_note"
        mr_iid = mr_obj.get("iid")
        source_branch = mr_obj.get("source_branch")
        head_sha = (mr_obj.get("last_commit") or {}).get("id")
        action = attrs.get("action") or "create"
        note_id = attrs.get("id")
    else:
        return None, "unsupported_event"

    if mr_iid is None and not source_branch:
        return None, "missing_mr_and_branch"

    routing_key = (
        f"{project_path}#mr#{mr_iid}"
        if mr_iid is not None
        else f"{project_path}#branch#{source_branch}"
    )

    metadata: dict[str, Any] = {
        "event_uuid": event_uuid,
        "event_type": event_type,
        "object_kind": payload.get("object_kind"),
        "project_path": project_path,
        "project_id": str(project_id) if project_id is not None else None,
        "mr_iid": str(mr_iid) if mr_iid is not None else None,
        "source_branch": source_branch,
        "head_sha": head_sha,
        "action": action,
        "pipeline_id": pipeline_id,
        "note_id": note_id,
        "routing_key": routing_key,
        "received_at": received_at,
    }
    return metadata, None


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    headers = event.get("headers") or {}
    secret_arn = os.environ["WEBHOOK_SECRET_ARN"]
    topic_arn = os.environ["SNS_TOPIC_ARN"]

    provided_token = _header(headers, "X-Gitlab-Token")
    expected_token = _get_webhook_secret(secret_arn)
    if not provided_token or not hmac.compare_digest(provided_token, expected_token):
        return _response(401, {"status": "unauthorized"})

    event_type = _header(headers, "X-Gitlab-Event")
    if event_type not in SUPPORTED_EVENTS:
        return _response(200, {"status": "ignored", "reason": "unsupported_event", "event_type": event_type})

    raw_body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw_body = base64.b64decode(raw_body).decode("utf-8")

    try:
        payload = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError:
        return _response(400, {"status": "bad_request", "reason": "invalid_json"})

    project_path = ((payload.get("project") or {}).get("path_with_namespace") or "").strip()
    if project_path.lower() not in _allowed_projects():
        return _response(403, {"status": "rejected", "reason": "disallowed_project", "project": project_path})

    event_uuid = _header(headers, "X-Gitlab-Event-UUID") or str(uuid.uuid4())
    received_at = datetime.now(timezone.utc).isoformat()

    metadata, ignore_reason = extract_mr_event_metadata(event_type, payload, event_uuid, received_at)
    if ignore_reason is not None or metadata is None:
        return _response(200, {"status": "ignored", "reason": ignore_reason})

    message_attributes = {
        "project_path": {"DataType": "String", "StringValue": metadata["project_path"]},
        "mr_iid": {"DataType": "String", "StringValue": metadata["mr_iid"] or "none"},
        "source_branch": {"DataType": "String", "StringValue": metadata["source_branch"] or "none"},
        "event_type": {"DataType": "String", "StringValue": metadata["event_type"]},
        "routing_key": {"DataType": "String", "StringValue": metadata["routing_key"]},
    }

    publish_result = _get_sns_client().publish(
        TopicArn=topic_arn,
        Message=json.dumps(metadata),
        MessageAttributes=message_attributes,
    )

    return _response(
        200,
        {
            "status": "enqueued",
            "message_id": publish_result.get("MessageId"),
            "event_uuid": event_uuid,
            "routing_key": metadata["routing_key"],
        },
    )
