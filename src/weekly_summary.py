import json
import logging
import os
from datetime import datetime, timezone
from functools import lru_cache

import boto3

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


@lru_cache(maxsize=1)
def dynamodb():
    return boto3.client("dynamodb")


@lru_cache(maxsize=1)
def s3():
    return boto3.client("s3")


def handler(event, context):
    pages = dynamodb().get_paginator("scan").paginate(
        TableName=os.environ["TABLE_NAME"],
        Select="COUNT",
        ConsistentRead=True,
    )
    total = sum(page["Count"] for page in pages)
    generated_at = datetime.now(timezone.utc)
    key = f"summaries/{generated_at.date().isoformat()}.json"
    summary = {
        "generated_at": generated_at.isoformat(),
        "total_items": total,
    }

    s3().put_object(
        Bucket=os.environ["SUMMARY_BUCKET"],
        Key=key,
        Body=json.dumps(summary).encode("utf-8"),
        ContentType="application/json",
    )
    logger.info("Wrote summary %s with %d items", key, total)
    return {"key": key, **summary}
