import base64
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import create_item


class CreateItemTests(unittest.TestCase):
    def setUp(self):
        self.table = Mock()
        self.table_patch = patch.object(create_item, "items_table", return_value=self.table)
        self.table_patch.start()
        self.addCleanup(self.table_patch.stop)

    def test_saves_json_and_returns_id(self):
        body = '{"name": "notebook", "price": 12.5, "tags": ["work"]}'

        result = create_item.handler({"body": body}, None)

        self.assertEqual(result["statusCode"], 201)
        saved = self.table.put_item.call_args.kwargs["Item"]
        response_body = json.loads(result["body"])
        self.assertEqual(saved["id"], response_body["id"])
        self.assertEqual(saved["created_at"], response_body["created_at"])
        self.assertEqual(saved["payload"], body)

    def test_accepts_base64_encoded_body(self):
        body = '{"name": "café"}'
        event = {
            "body": base64.b64encode(body.encode()).decode(),
            "isBase64Encoded": True,
        }

        self.assertEqual(create_item.handler(event, None)["statusCode"], 201)
        self.assertEqual(self.table.put_item.call_args.kwargs["Item"]["payload"], body)

    def test_rejects_invalid_or_non_object_json(self):
        for body in (None, "", "{", "[]", "null", '{"value": NaN}', '{"value": Infinity}'):
            with self.subTest(body=body):
                result = create_item.handler({"body": body}, None)
                self.assertEqual(result["statusCode"], 400)
        self.table.put_item.assert_not_called()

    def test_rejects_invalid_base64(self):
        result = create_item.handler(
            {"body": "!!", "isBase64Encoded": True}, None
        )
        self.assertEqual(result["statusCode"], 400)
        self.table.put_item.assert_not_called()

    def test_rejects_body_over_size_limit(self):
        body = json.dumps({"value": "a" * create_item.MAX_BODY_BYTES})
        result = create_item.handler({"body": body}, None)
        self.assertEqual(result["statusCode"], 413)
        self.table.put_item.assert_not_called()

    def test_storage_failure_is_not_reported_as_success(self):
        self.table.put_item.side_effect = ClientError(
            {"Error": {"Code": "InternalServerError", "Message": "failure"}},
            "PutItem",
        )

        with self.assertLogs(create_item.logger, level="ERROR"):
            result = create_item.handler({"body": "{}"}, None)

        self.assertEqual(result["statusCode"], 500)
        self.assertNotIn("id", json.loads(result["body"]))


if __name__ == "__main__":
    unittest.main()
