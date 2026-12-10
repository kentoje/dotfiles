"""Unit tests for the GitLab webhook receiver Lambda handler."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import MagicMock, patch

import handler


class WebhookReceiverTests(unittest.TestCase):
    def setUp(self) -> None:
        handler._secret_cache["value"] = None
        handler._secret_cache["fetched_at"] = 0.0
        self.env_patch = patch.dict(
            os.environ,
            {
                "WEBHOOK_SECRET_ARN": "arn:aws:secretsmanager:us-west-2:123456789012:secret:test",
                "SNS_TOPIC_ARN": "arn:aws:sns:us-west-2:123456789012:gitlab-mr-watcher-events",
                "ALLOWED_PROJECTS": (
                    "example-org/group/app-a,"
                    "example-org/group/app-b,"
                    "example-org/group/app-c"
                ),
            },
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()

    def _mock_clients(self, secret: str = "super-secret"):
        secrets_client = MagicMock()
        secrets_client.get_secret_value.return_value = {"SecretString": secret}
        sns_client = MagicMock()
        sns_client.publish.return_value = {"MessageId": "msg-123"}
        return secrets_client, sns_client

    def test_rejects_invalid_token(self) -> None:
        secrets_client, sns_client = self._mock_clients("expected-secret")
        with patch.object(handler, "_get_secrets_client", return_value=secrets_client), patch.object(
            handler, "_get_sns_client", return_value=sns_client
        ):
            res = handler.lambda_handler(
                {
                    "headers": {"X-Gitlab-Token": "wrong", "X-Gitlab-Event": "Merge Request Hook"},
                    "body": "{}",
                },
                None,
            )
        self.assertEqual(res["statusCode"], 401)
        sns_client.publish.assert_not_called()

    def test_rejects_disallowed_project(self) -> None:
        secrets_client, sns_client = self._mock_clients()
        with patch.object(handler, "_get_secrets_client", return_value=secrets_client), patch.object(
            handler, "_get_sns_client", return_value=sns_client
        ):
            res = handler.lambda_handler(
                {
                    "headers": {"X-Gitlab-Token": "super-secret", "X-Gitlab-Event": "Merge Request Hook"},
                    "body": json.dumps({"project": {"path_with_namespace": "example-org/group/other-repo"}}),
                },
                None,
            )
        self.assertEqual(res["statusCode"], 403)
        sns_client.publish.assert_not_called()

    def test_enqueues_mr_event_with_routing_key(self) -> None:
        secrets_client, sns_client = self._mock_clients()
        payload = {
            "object_kind": "merge_request",
            "project": {"id": 10001, "path_with_namespace": "example-org/group/app-a"},
            "object_attributes": {
                "iid": 72,
                "source_branch": "feat/example-branch",
                "action": "update",
                "last_commit": {"id": "0123456789abcdef0123456789abcdef01234567"},
            },
        }
        with patch.object(handler, "_get_secrets_client", return_value=secrets_client), patch.object(
            handler, "_get_sns_client", return_value=sns_client
        ):
            res = handler.lambda_handler(
                {
                    "headers": {
                        "x-gitlab-token": "super-secret",
                        "x-gitlab-event": "Merge Request Hook",
                        "x-gitlab-event-uuid": "uuid-1",
                    },
                    "body": json.dumps(payload),
                },
                None,
            )
        self.assertEqual(res["statusCode"], 200)
        body = json.loads(res["body"])
        self.assertEqual(body["status"], "enqueued")
        self.assertEqual(body["routing_key"], "example-org/group/app-a#mr#72")
        sns_client.publish.assert_called_once()
        publish_kwargs = sns_client.publish.call_args.kwargs
        self.assertEqual(
            publish_kwargs["MessageAttributes"]["routing_key"]["StringValue"],
            "example-org/group/app-a#mr#72",
        )

    def test_ignores_non_mr_note(self) -> None:
        secrets_client, sns_client = self._mock_clients()
        payload = {
            "object_kind": "note",
            "project": {"id": 10001, "path_with_namespace": "example-org/group/app-a"},
            "object_attributes": {"noteable_type": "Issue", "id": 99},
        }
        with patch.object(handler, "_get_secrets_client", return_value=secrets_client), patch.object(
            handler, "_get_sns_client", return_value=sns_client
        ):
            res = handler.lambda_handler(
                {
                    "headers": {"X-Gitlab-Token": "super-secret", "X-Gitlab-Event": "Note Hook"},
                    "body": json.dumps(payload),
                },
                None,
            )
        self.assertEqual(res["statusCode"], 200)
        self.assertEqual(json.loads(res["body"])["reason"], "non_mr_note")
        sns_client.publish.assert_not_called()

    def test_ignores_default_branch_pipeline(self) -> None:
        secrets_client, sns_client = self._mock_clients()
        payload = {
            "object_kind": "pipeline",
            "project": {
                "id": 10001,
                "path_with_namespace": "example-org/group/app-a",
                "default_branch": "main",
            },
            "object_attributes": {"id": 555, "ref": "main", "sha": "abc123", "status": "success"},
            "merge_request": None,
        }
        with patch.object(handler, "_get_secrets_client", return_value=secrets_client), patch.object(
            handler, "_get_sns_client", return_value=sns_client
        ):
            res = handler.lambda_handler(
                {
                    "headers": {"X-Gitlab-Token": "super-secret", "X-Gitlab-Event": "Pipeline Hook"},
                    "body": json.dumps(payload),
                },
                None,
            )
        self.assertEqual(res["statusCode"], 200)
        self.assertEqual(json.loads(res["body"])["reason"], "default_branch_pipeline")
        sns_client.publish.assert_not_called()

    def test_routes_branch_pipeline_without_mr_object(self) -> None:
        secrets_client, sns_client = self._mock_clients()
        payload = {
            "object_kind": "pipeline",
            "project": {
                "id": 10002,
                "path_with_namespace": "example-org/group/app-c",
                "default_branch": "main",
            },
            "object_attributes": {"id": 777, "ref": "feat/my-branch", "sha": "def456", "status": "failed"},
            "merge_request": None,
        }
        with patch.object(handler, "_get_secrets_client", return_value=secrets_client), patch.object(
            handler, "_get_sns_client", return_value=sns_client
        ):
            res = handler.lambda_handler(
                {
                    "headers": {"X-Gitlab-Token": "super-secret", "X-Gitlab-Event": "Pipeline Hook"},
                    "body": json.dumps(payload),
                },
                None,
            )
        self.assertEqual(res["statusCode"], 200)
        self.assertEqual(
            json.loads(res["body"])["routing_key"],
            "example-org/group/app-c#branch#feat/my-branch",
        )


if __name__ == "__main__":
    unittest.main()
