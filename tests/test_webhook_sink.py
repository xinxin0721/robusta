from unittest.mock import MagicMock, patch, call

import pytest
from requests.exceptions import ConnectionError, HTTPError

from robusta.core.reporting import Finding
from robusta.core.sinks.webhook.webhook_sink import WebhookSink
from robusta.core.sinks.webhook.webhook_sink_params import (
    WebhookSinkConfigWrapper,
    WebhookSinkParams,
)


class MockRegistry:
    def get_global_config(self) -> dict:
        return {
            "account_id": "test-account",
            "cluster_name": "test-cluster",
            "signing_key": "test-key",
        }


def create_sink(
    url="https://example.com/webhook",
    format="text",
    timeout=None,
    retries=0,
    authorization=None,
    slack_webhook=False,
):
    params = WebhookSinkParams(
        name="test_webhook",
        url=url,
        format=format,
        timeout=timeout,
        retries=retries,
        authorization=authorization,
        slack_webhook=slack_webhook,
    )
    wrapper = WebhookSinkConfigWrapper(webhook_sink=params)
    return WebhookSink(wrapper, MockRegistry())


def create_finding():
    return Finding(
        title="Test Alert",
        description="Something happened",
        aggregation_key="test-key",
        add_silence_url=False,
    )


# --- Parameter parsing tests ---


class TestWebhookSinkParams:
    def test_default_params(self):
        sink = create_sink()
        assert sink.timeout is None
        assert sink.retries == 0

    def test_custom_timeout(self):
        sink = create_sink(timeout=5.0)
        assert sink.timeout == 5.0

    def test_custom_retries(self):
        sink = create_sink(retries=3)
        assert sink.retries == 3

    def test_negative_retries_rejected(self):
        with pytest.raises(ValueError, match="retries must be >= 0"):
            create_sink(retries=-1)


# --- Timeout passthrough tests ---


class TestTimeoutPassthrough:
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_text_post_passes_timeout(self, mock_post):
        sink = create_sink(format="text", timeout=10.0)
        sink.write_finding(create_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] == 10.0

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_json_post_passes_timeout(self, mock_post):
        sink = create_sink(format="json", timeout=7.5)
        sink.write_finding(create_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] == 7.5

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_slack_webhook_passes_timeout(self, mock_post):
        sink = create_sink(format="json", slack_webhook=True, timeout=3.0)
        sink.write_finding(create_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] == 3.0

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_no_timeout_by_default(self, mock_post):
        sink = create_sink(format="text")
        sink.write_finding(create_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] is None


# --- Authorization header tests ---


class TestAuthorizationHeader:
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_authorization_header_text(self, mock_post):
        sink = create_sink(format="text", authorization="Bearer my-token", timeout=5.0)
        sink.write_finding(create_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        headers = mock_post.call_args.kwargs["headers"]
        assert headers == {"Authorization": "Bearer my-token"}

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_authorization_header_json(self, mock_post):
        sink = create_sink(format="json", authorization="Bearer my-token", retries=2)
        sink.write_finding(create_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        headers = mock_post.call_args.kwargs["headers"]
        assert headers == {"Authorization": "Bearer my-token"}

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_no_authorization_header(self, mock_post):
        sink = create_sink(format="text")
        sink.write_finding(create_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["headers"] is None


# --- Retry behavior tests ---


class TestRetryBehavior:
    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_no_retry_by_default(self, mock_post, mock_sleep):
        mock_post.side_effect = ConnectionError("refused")
        sink = create_sink(format="text")

        sink.write_finding(create_finding(), platform_enabled=False)

        assert mock_post.call_count == 1
        mock_sleep.assert_not_called()

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retry_on_failure(self, mock_post, mock_sleep):
        mock_post.side_effect = ConnectionError("refused")
        sink = create_sink(format="text", retries=2)

        sink.write_finding(create_finding(), platform_enabled=False)

        assert mock_post.call_count == 3  # 1 initial + 2 retries

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retry_succeeds_on_second_attempt(self, mock_post, mock_sleep):
        mock_post.side_effect = [ConnectionError("refused"), MagicMock()]
        sink = create_sink(format="json", retries=2)

        sink.write_finding(create_finding(), platform_enabled=False)

        assert mock_post.call_count == 2  # stopped after success

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retry_backoff_delay(self, mock_post, mock_sleep):
        mock_post.side_effect = ConnectionError("refused")
        sink = create_sink(format="text", retries=3)

        sink.write_finding(create_finding(), platform_enabled=False)

        assert mock_sleep.call_args_list == [
            call(1),   # 2^0
            call(2),   # 2^1
            call(4),   # 2^2
        ]

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retry_json_format(self, mock_post, mock_sleep):
        mock_post.side_effect = [ConnectionError("refused"), MagicMock()]
        sink = create_sink(format="json", retries=1)

        sink.write_finding(create_finding(), platform_enabled=False)

        assert mock_post.call_count == 2

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retry_preserves_authorization(self, mock_post, mock_sleep):
        mock_post.side_effect = [ConnectionError("refused"), MagicMock()]
        sink = create_sink(format="text", authorization="Bearer secret", retries=1)

        sink.write_finding(create_finding(), platform_enabled=False)

        for c in mock_post.call_args_list:
            assert c.kwargs["headers"] == {"Authorization": "Bearer secret"}
            assert "timeout" in c.kwargs
