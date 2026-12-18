import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import weekly_summary


class WeeklySummaryTests(unittest.TestCase):
    def setUp(self):
        self.dynamodb = Mock()
        self.s3 = Mock()
        self.paginator = self.dynamodb.get_paginator.return_value
        self.env_patch = patch.dict(
            "os.environ", {"TABLE_NAME": "test-table", "SUMMARY_BUCKET": "test-bucket"}
        )
        self.db_patch = patch.object(weekly_summary, "dynamodb", return_value=self.dynamodb)
        self.s3_patch = patch.object(weekly_summary, "s3", return_value=self.s3)
        for active_patch in (self.env_patch, self.db_patch, self.s3_patch):
            active_patch.start()
            self.addCleanup(active_patch.stop)

    def test_counts_all_pages_and_writes_json_report(self):
        self.paginator.paginate.return_value = [{"Count": 2}, {"Count": 3}]

        result = weekly_summary.handler({}, None)

        self.dynamodb.get_paginator.assert_called_once_with("scan")
        self.paginator.paginate.assert_called_once_with(
            TableName="test-table", Select="COUNT", ConsistentRead=True
        )
        saved = self.s3.put_object.call_args.kwargs
        self.assertEqual(saved["Bucket"], "test-bucket")
        self.assertEqual(saved["Key"], result["key"])
        self.assertTrue(saved["Key"].startswith("summaries/"))
        self.assertEqual(saved["ContentType"], "application/json")
        self.assertEqual(json.loads(saved["Body"]), {
            "generated_at": result["generated_at"],
            "total_items": 5,
        })

    def test_scan_failure_does_not_write_a_report(self):
        self.paginator.paginate.side_effect = RuntimeError("scan failed")

        with self.assertRaisesRegex(RuntimeError, "scan failed"):
            weekly_summary.handler({}, None)

        self.s3.put_object.assert_not_called()

    def test_s3_failure_is_propagated(self):
        self.paginator.paginate.return_value = [{"Count": 0}]
        self.s3.put_object.side_effect = RuntimeError("upload failed")

        with self.assertRaisesRegex(RuntimeError, "upload failed"):
            weekly_summary.handler({}, None)


if __name__ == "__main__":
    unittest.main()
