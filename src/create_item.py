import base64
import binascii
import json
import logging
import os
from datetime import datetime, timezone
from functools import lru_cache
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 64 * 1024


@lru_cache(maxsize=1)
def items_table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def reject_nonfinite(value):
    raise ValueError(f"Invalid JSON number: {value}")


def handler(event, context):
    body = event.get("body")
    if not isinstance(body, str):
        return response(400, {"message": "Request body must be a JSON object."})

    try:
        if event.get("isBase64Encoded", False):
            body = base64.b64decode(body, validate=True).decode("utf-8")
        if len(body.encode("utf-8")) > MAX_BODY_BYTES:
            return response(413, {"message": "Request body exceeds 64 KiB."})
        payload = json.loads(body, parse_constant=reject_nonfinite)
    except (ValueError, UnicodeError, binascii.Error, RecursionError):
        return response(400, {"message": "Request body must be a valid JSON object."})

    if not isinstance(payload, dict):
        return response(400, {"message": "Request body must be a JSON object."})

    item_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    try:
        items_table().put_item(
            Item={"id": item_id, "created_at": created_at, "payload": body}
        )
    except (BotoCoreError, ClientError):
        logger.exception("Could not save item")
        return response(500, {"message": "Could not save item."})

    return response(201, {"id": item_id, "created_at": created_at})
