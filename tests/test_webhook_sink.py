from unittest.mock import MagicMock, patch, call

import pytest
import requests

from robusta.core.reporting.base import Finding, FindingSeverity, FindingSubject
from robusta.core.sinks.webhook.webhook_sink import WebhookSink
from robusta.core.sinks.webhook.webhook_sink_params import (
    WebhookSinkConfigWrapper,
    WebhookSinkParams,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_finding(**kwargs):
    """Create a minimal Finding for testing."""
    defaults = dict(
        title="Test Finding",
        aggregation_key="test",
        severity=FindingSeverity.HIGH,
        description="desc",
        subject=FindingSubject(name="pod", namespace="ns"),
    )
    defaults.update(kwargs)
    return Finding(**defaults)


def _make_registry():
    """Create a registry mock that returns sensible global_config values."""
    registry = MagicMock()
    registry.get_global_config.return_value = {
        "account_id": "test-account",
        "cluster_name": "test-cluster",
        "signing_key": "",
    }
    return registry


def _make_sink(**overrides) -> WebhookSink:
    """Build a WebhookSink with sensible defaults, allowing field overrides."""
    params_kwargs = dict(
        name="test-sink",
        url="https://example.com/hook",
    )
    params_kwargs.update(overrides)
    params = WebhookSinkParams(**params_kwargs)
    config = WebhookSinkConfigWrapper(webhook_sink=params)
    return WebhookSink(config, _make_registry())


# ---------------------------------------------------------------------------
# Parameter parsing tests
# ---------------------------------------------------------------------------

class TestWebhookSinkParamsParsing:

    def test_defaults(self):
        """Default values should preserve original behaviour (no timeout, no retries)."""
        sink = _make_sink()
        assert sink.timeout is None
        assert sink.retries == 0

    def test_custom_timeout_and_retries(self):
        sink = _make_sink(timeout=10.0, retries=3)
        assert sink.timeout == 10.0
        assert sink.retries == 3

    def test_negative_retries_rejected(self):
        with pytest.raises(Exception):
            _make_sink(retries=-1)

    def test_zero_timeout_rejected(self):
        with pytest.raises(Exception):
            _make_sink(timeout=0)

    def test_negative_timeout_rejected(self):
        with pytest.raises(Exception):
            _make_sink(timeout=-5)

    def test_authorization_becomes_header(self):
        sink = _make_sink(authorization="Bearer secret-token")
        assert sink.headers == {"Authorization": "Bearer secret-token"}

    def test_no_authorization_means_no_header(self):
        sink = _make_sink()
        assert sink.headers is None


# ---------------------------------------------------------------------------
# Sending behaviour tests
# ---------------------------------------------------------------------------

class TestWebhookSinkSending:

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_text_format_passes_timeout(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="text", timeout=5.0)
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] == 5.0

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_json_format_passes_timeout(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="json", timeout=8.0)
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] == 8.0

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_slack_webhook_passes_timeout(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="json", slack_webhook=True, timeout=3.0)
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] == 3.0

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_default_timeout_is_none(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="text")
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["timeout"] is None


# ---------------------------------------------------------------------------
# Retry tests
# ---------------------------------------------------------------------------

class TestWebhookSinkRetries:

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_no_retries_by_default(self, mock_post, mock_sleep):
        mock_post.side_effect = requests.exceptions.ConnectionError("boom")

        sink = _make_sink(format="text")
        # Should not raise; the outer try/except logs it.
        sink.write_finding(_make_finding(), platform_enabled=False)

        assert mock_post.call_count == 1
        mock_sleep.assert_not_called()

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retries_on_failure_then_succeeds(self, mock_post, mock_sleep):
        fail_resp = MagicMock()
        fail_resp.raise_for_status.side_effect = requests.exceptions.HTTPError("500")
        ok_resp = MagicMock()
        ok_resp.raise_for_status = MagicMock()

        mock_post.side_effect = [fail_resp, ok_resp]

        sink = _make_sink(format="text", retries=2)
        sink.write_finding(_make_finding(), platform_enabled=False)

        assert mock_post.call_count == 2
        mock_sleep.assert_called_once_with(1)  # backoff: 2**0 = 1

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_all_retries_exhausted(self, mock_post, mock_sleep):
        mock_post.side_effect = requests.exceptions.Timeout("timed out")

        sink = _make_sink(format="json", retries=3)
        # Should not raise; the outer try/except logs it.
        sink.write_finding(_make_finding(), platform_enabled=False)

        # 1 initial + 3 retries = 4 calls
        assert mock_post.call_count == 4
        assert mock_sleep.call_count == 3

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_backoff_caps_at_30(self, mock_post, mock_sleep):
        mock_post.side_effect = requests.exceptions.ConnectionError("boom")

        sink = _make_sink(format="text", retries=6)
        sink.write_finding(_make_finding(), platform_enabled=False)

        expected_backoffs = [1, 2, 4, 8, 16, 30]  # 2**5=32 -> capped to 30
        actual_backoffs = [c.args[0] for c in mock_sleep.call_args_list]
        assert actual_backoffs == expected_backoffs

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retries_work_for_json_format(self, mock_post, mock_sleep):
        fail_resp = MagicMock()
        fail_resp.raise_for_status.side_effect = requests.exceptions.HTTPError("502")
        ok_resp = MagicMock()
        ok_resp.raise_for_status = MagicMock()

        mock_post.side_effect = [fail_resp, ok_resp]

        sink = _make_sink(format="json", retries=1)
        sink.write_finding(_make_finding(), platform_enabled=False)

        assert mock_post.call_count == 2

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_retries_work_for_slack_webhook(self, mock_post, mock_sleep):
        mock_post.side_effect = requests.exceptions.ConnectionError("network down")

        sink = _make_sink(format="json", slack_webhook=True, retries=2)
        sink.write_finding(_make_finding(), platform_enabled=False)

        # 1 initial + 2 retries = 3 calls
        assert mock_post.call_count == 3


# ---------------------------------------------------------------------------
# Authorization header tests
# ---------------------------------------------------------------------------

class TestWebhookSinkAuthHeader:

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_auth_header_sent_in_text_mode(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="text", authorization="Bearer abc123")
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["headers"] == {"Authorization": "Bearer abc123"}

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_auth_header_sent_in_json_mode(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="json", authorization="token xyz")
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["headers"] == {"Authorization": "token xyz"}

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_auth_header_sent_in_slack_webhook_mode(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="json", slack_webhook=True, authorization="secret")
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["headers"] == {"Authorization": "secret"}

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_no_auth_header_when_not_configured(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mock_post.return_value.raise_for_status = MagicMock()

        sink = _make_sink(format="text")
        sink.write_finding(_make_finding(), platform_enabled=False)

        mock_post.assert_called_once()
        assert mock_post.call_args.kwargs["headers"] is None

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_auth_header_present_on_retries(self, mock_post, mock_sleep):
        fail_resp = MagicMock()
        fail_resp.raise_for_status.side_effect = requests.exceptions.HTTPError("500")
        ok_resp = MagicMock()
        ok_resp.raise_for_status = MagicMock()

        mock_post.side_effect = [fail_resp, ok_resp]

        sink = _make_sink(format="text", authorization="Bearer tok", retries=1)
        sink.write_finding(_make_finding(), platform_enabled=False)

        assert mock_post.call_count == 2
        for c in mock_post.call_args_list:
            assert c.kwargs["headers"] == {"Authorization": "Bearer tok"}


# ---------------------------------------------------------------------------
# _post_with_retry unit tests
# ---------------------------------------------------------------------------

class TestPostWithRetry:

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_success_returns_response(self, mock_post):
        resp = MagicMock(status_code=200)
        resp.raise_for_status = MagicMock()
        mock_post.return_value = resp

        sink = _make_sink()
        result = sink._post_with_retry(data=b"hello")

        assert result is resp

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_passes_kwargs_to_requests(self, mock_post):
        resp = MagicMock(status_code=200)
        resp.raise_for_status = MagicMock()
        mock_post.return_value = resp

        sink = _make_sink(timeout=7.5, authorization="Bearer t")
        sink._post_with_retry(json={"key": "val"})

        mock_post.assert_called_once_with(
            "https://example.com/hook",
            json={"key": "val"},
            headers={"Authorization": "Bearer t"},
            timeout=7.5,
        )

    @patch("robusta.core.sinks.webhook.webhook_sink.time.sleep")
    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_raises_after_all_retries_fail(self, mock_post, mock_sleep):
        mock_post.side_effect = requests.exceptions.ConnectionError("down")

        sink = _make_sink(retries=2)
        with pytest.raises(requests.exceptions.ConnectionError):
            sink._post_with_retry(data=b"x")

        assert mock_post.call_count == 3

    @patch("robusta.core.sinks.webhook.webhook_sink.requests.post")
    def test_no_retry_on_success(self, mock_post):
        resp = MagicMock(status_code=200)
        resp.raise_for_status = MagicMock()
        mock_post.return_value = resp

        sink = _make_sink(retries=5)
        sink._post_with_retry(data=b"ok")

        mock_post.assert_called_once()
