import json
import time
from datetime import datetime, timezone
from unittest import mock

import pytest
import responses
from requests.exceptions import ConnectionError as RequestsConnectionError

from robusta.runner.web_api import WebApi
from robusta.core.model.helm_release import HelmRelease, Info, Chart, Metadata

TRIGGER_URL = "http://127.0.0.1:5000/api/trigger"
HELM_URL = "http://127.0.0.1:5000/api/helm-releases"


@pytest.fixture
def mock_sleep():
    with mock.patch("time.sleep"):
        yield


@pytest.fixture
def sample_release():
    return HelmRelease(
        name="test-release",
        info=Info(
            first_deployed=datetime(2024, 1, 1, tzinfo=timezone.utc),
            last_deployed=datetime(2024, 1, 1, tzinfo=timezone.utc),
            status="deployed",
        ),
        chart=Chart(metadata=Metadata(name="test-chart", version="1.0.0")),
        version=1,
        namespace="default",
    )


# ---------------------------------------------------------------------------
# Retry logic (shared __post, tested via run_manual_action)
# ---------------------------------------------------------------------------

class TestPostRetryLogic:

    @responses.activate
    def test_success_first_attempt(self, mock_sleep):
        """200 returns immediately, no retry, no sleep."""
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=5)

        assert result == 200
        assert len(responses.calls) == 1
        time.sleep.assert_not_called()

    @responses.activate
    def test_5xx_then_success(self, mock_sleep):
        """5xx triggers retry; succeeds on 3rd attempt."""
        responses.add(responses.POST, TRIGGER_URL, status=503)
        responses.add(responses.POST, TRIGGER_URL, status=503)
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action("test_action", retries=4, timeout_delay=10)

        assert result == 200
        assert len(responses.calls) == 3
        assert time.sleep.call_count == 2
        time.sleep.assert_called_with(10)

    @responses.activate
    def test_5xx_retries_exhausted(self, mock_sleep):
        """All 5xx: retries exhausted, returns last status code."""
        for _ in range(4):
            responses.add(responses.POST, TRIGGER_URL, status=503)

        result = WebApi.run_manual_action("test_action", retries=4, timeout_delay=1)

        assert result == 503
        assert len(responses.calls) == 4
        assert time.sleep.call_count == 4

    @responses.activate
    def test_4xx_no_retry(self, mock_sleep):
        """4xx is a client error: no retry."""
        responses.add(responses.POST, TRIGGER_URL, status=400)

        result = WebApi.run_manual_action("test_action", retries=4, timeout_delay=1)

        assert result == 400
        assert len(responses.calls) == 1
        time.sleep.assert_not_called()

    @responses.activate
    def test_404_no_retry(self, mock_sleep):
        """404 is a client error: no retry."""
        responses.add(responses.POST, TRIGGER_URL, status=404)

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=1)

        assert result == 404
        assert len(responses.calls) == 1

    @responses.activate
    def test_connection_error_retries(self, mock_sleep):
        """Connection errors trigger all retries, returns -1."""
        for _ in range(3):
            responses.add(
                responses.POST, TRIGGER_URL,
                body=RequestsConnectionError("Connection refused"),
            )

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=2)

        assert result == -1
        assert len(responses.calls) == 3
        assert time.sleep.call_count == 3

    @responses.activate
    def test_connection_error_then_success(self, mock_sleep):
        """Connection error on first attempt, success on retry."""
        responses.add(
            responses.POST, TRIGGER_URL,
            body=RequestsConnectionError("Connection refused"),
        )
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=5)

        assert result == 200
        assert len(responses.calls) == 2
        time.sleep.assert_called_once_with(5)

    @responses.activate
    def test_mixed_5xx_connection_then_success(self, mock_sleep):
        """Mixed 5xx and connection errors, eventually succeeds."""
        responses.add(responses.POST, TRIGGER_URL, status=500)
        responses.add(
            responses.POST, TRIGGER_URL,
            body=RequestsConnectionError("Connection reset"),
        )
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action("test_action", retries=4, timeout_delay=1)

        assert result == 200
        assert len(responses.calls) == 3

    @responses.activate
    def test_retries_default_is_one(self, mock_sleep):
        """Default retries=1 means only one attempt."""
        responses.add(responses.POST, TRIGGER_URL, status=500)

        result = WebApi.run_manual_action("test_action")

        assert result == 500
        assert len(responses.calls) == 1


# ---------------------------------------------------------------------------
# run_manual_action specific
# ---------------------------------------------------------------------------

class TestRunManualAction:

    @responses.activate
    def test_returns_int_on_success(self, mock_sleep):
        """Return value is int 200."""
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action(
            action_name="test_action",
            action_params={"key": "value"},
            sinks=["sink1"],
            retries=2,
            timeout_delay=1,
        )

        assert result == 200
        assert isinstance(result, int)

    @responses.activate
    def test_request_body_contains_action_data(self, mock_sleep):
        """Request body has correct fields."""
        responses.add(responses.POST, TRIGGER_URL, status=200)

        WebApi.run_manual_action(
            action_name="my_action",
            action_params={"param1": "val1"},
            sinks=["my_sink"],
        )

        body = json.loads(responses.calls[0].request.body)
        assert body["action_name"] == "my_action"
        assert body["action_params"] == {"param1": "val1"}
        assert body["sinks"] == ["my_sink"]


# ---------------------------------------------------------------------------
# send_helm_release_events specific
# ---------------------------------------------------------------------------

class TestSendHelmReleaseEvents:

    @responses.activate
    def test_success(self, mock_sleep, sample_release):
        """200 on first attempt."""
        responses.add(responses.POST, HELM_URL, status=200)

        result = WebApi.send_helm_release_events(
            release_data=[sample_release], retries=2, timeout_delay=1,
        )

        assert result == 200
        assert len(responses.calls) == 1

    @responses.activate
    def test_retry_on_5xx(self, mock_sleep, sample_release):
        """5xx triggers retry, succeeds on 2nd attempt."""
        responses.add(responses.POST, HELM_URL, status=500)
        responses.add(responses.POST, HELM_URL, status=200)

        result = WebApi.send_helm_release_events(
            release_data=[sample_release], retries=3, timeout_delay=1,
        )

        assert result == 200
        assert len(responses.calls) == 2

    @responses.activate
    def test_retries_exhausted_returns_status(self, mock_sleep, sample_release):
        """All 5xx: returns last status code."""
        for _ in range(3):
            responses.add(responses.POST, HELM_URL, status=503)

        result = WebApi.send_helm_release_events(
            release_data=[sample_release], retries=3, timeout_delay=1,
        )

        assert result == 503
        assert len(responses.calls) == 3

    @responses.activate
    def test_connection_error_retries(self, mock_sleep, sample_release):
        """Connection errors exhaust retries, returns -1."""
        for _ in range(2):
            responses.add(
                responses.POST, HELM_URL,
                body=RequestsConnectionError("Connection refused"),
            )

        result = WebApi.send_helm_release_events(
            release_data=[sample_release], retries=2, timeout_delay=1,
        )

        assert result == -1
        assert len(responses.calls) == 2
