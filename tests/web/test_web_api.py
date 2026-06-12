from datetime import datetime
from unittest.mock import patch

import pytest
import responses
from requests.exceptions import ConnectionError

from robusta.core.model.helm_release import Chart, HelmRelease, Info, Metadata
from robusta.runner.web_api import WebApi

TRIGGER_URL = "http://127.0.0.1:5000/api/trigger"
HELM_URL = "http://127.0.0.1:5000/api/helm-releases"


@pytest.fixture
def mock_sleep():
    with patch("robusta.runner.web_api.time.sleep") as m:
        yield m


@pytest.fixture
def sample_release():
    return HelmRelease(
        name="my-release",
        info=Info(
            first_deployed=datetime(2024, 1, 1),
            last_deployed=datetime(2024, 1, 2),
            description="test",
            status="deployed",
            notes="",
        ),
        chart=Chart(metadata=Metadata(name="my-chart", version="1.0.0", description="test", apiVersion="v2", appVersion="1.0")),
        version=1,
        namespace="default",
    )


class TestRunManualAction:

    @responses.activate
    def test_success_on_first_attempt(self, mock_sleep):
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=1)

        assert result == 200
        assert len(responses.calls) == 1
        mock_sleep.assert_not_called()

    @responses.activate
    def test_retry_on_5xx_then_success(self, mock_sleep):
        responses.add(responses.POST, TRIGGER_URL, status=500)
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=2)

        assert result == 200
        assert len(responses.calls) == 2
        mock_sleep.assert_called_once_with(2)

    @responses.activate
    def test_retry_on_connection_error_then_success(self, mock_sleep):
        responses.add(responses.POST, TRIGGER_URL, body=ConnectionError("connection refused"))
        responses.add(responses.POST, TRIGGER_URL, status=200)

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=2)

        assert result == 200
        assert len(responses.calls) == 2
        mock_sleep.assert_called_once_with(2)

    @responses.activate
    def test_retries_exhausted_5xx(self, mock_sleep):
        responses.add(responses.POST, TRIGGER_URL, status=503)
        responses.add(responses.POST, TRIGGER_URL, status=503)
        responses.add(responses.POST, TRIGGER_URL, status=503)

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=1)

        assert result == 503
        assert len(responses.calls) == 3
        assert mock_sleep.call_count == 2

    @responses.activate
    def test_retries_exhausted_connection_error(self, mock_sleep):
        responses.add(responses.POST, TRIGGER_URL, body=ConnectionError("refused"))
        responses.add(responses.POST, TRIGGER_URL, body=ConnectionError("refused"))
        responses.add(responses.POST, TRIGGER_URL, body=ConnectionError("refused"))

        result = WebApi.run_manual_action("test_action", retries=3, timeout_delay=1)

        assert result == -1
        assert len(responses.calls) == 3
        assert mock_sleep.call_count == 2


class TestSendHelmReleaseEvents:

    @responses.activate
    def test_success_on_first_attempt(self, mock_sleep, sample_release):
        responses.add(responses.POST, HELM_URL, status=200)

        result = WebApi.send_helm_release_events([sample_release], retries=3, timeout_delay=1)

        assert result == 200
        assert len(responses.calls) == 1
        mock_sleep.assert_not_called()

    @responses.activate
    def test_retry_on_5xx_then_success(self, mock_sleep, sample_release):
        responses.add(responses.POST, HELM_URL, status=500)
        responses.add(responses.POST, HELM_URL, status=200)

        result = WebApi.send_helm_release_events([sample_release], retries=3, timeout_delay=2)

        assert result == 200
        assert len(responses.calls) == 2
        mock_sleep.assert_called_once_with(2)

    @responses.activate
    def test_retries_exhausted_5xx(self, mock_sleep, sample_release):
        responses.add(responses.POST, HELM_URL, status=502)
        responses.add(responses.POST, HELM_URL, status=502)
        responses.add(responses.POST, HELM_URL, status=502)

        result = WebApi.send_helm_release_events([sample_release], retries=3, timeout_delay=1)

        assert result == 502
        assert len(responses.calls) == 3
        assert mock_sleep.call_count == 2

    @responses.activate
    def test_retry_on_connection_error_then_success(self, mock_sleep, sample_release):
        responses.add(responses.POST, HELM_URL, body=ConnectionError("refused"))
        responses.add(responses.POST, HELM_URL, status=200)

        result = WebApi.send_helm_release_events([sample_release], retries=3, timeout_delay=2)

        assert result == 200
        assert len(responses.calls) == 2
        mock_sleep.assert_called_once_with(2)

    @responses.activate
    def test_retries_exhausted_connection_error(self, mock_sleep, sample_release):
        responses.add(responses.POST, HELM_URL, body=ConnectionError("refused"))
        responses.add(responses.POST, HELM_URL, body=ConnectionError("refused"))
        responses.add(responses.POST, HELM_URL, body=ConnectionError("refused"))

        result = WebApi.send_helm_release_events([sample_release], retries=3, timeout_delay=1)

        assert result == -1
        assert len(responses.calls) == 3
        assert mock_sleep.call_count == 2
