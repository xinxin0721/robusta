"""
Regression tests for HPA alert subject namespace handling.

Covers:
- get_alert_subject() when alert has namespace label
- get_alert_subject() when alert lacks namespace label but HPA metadata has namespace
- get_alert_subject() when no HPA object is available (unresolved fallback)
- create_default_finding() propagates correct namespace
- get_prometheus_silence_url() includes namespace for HPA alerts
"""
from datetime import datetime, timezone
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import pytest

from robusta.core.reporting import Finding, FindingSeverity, FindingSource, FindingSubject, FindingSubjectType
from robusta.integrations.prometheus.models import PrometheusAlert, PrometheusKubernetesAlert


def _make_alert(labels=None, annotations=None, status="firing") -> PrometheusAlert:
    """Helper to build a minimal PrometheusAlert."""
    return PrometheusAlert(
        startsAt=datetime(2024, 1, 1, tzinfo=timezone.utc),
        endsAt=datetime(2024, 1, 1, 1, tzinfo=timezone.utc),
        generatorURL="http://prometheus/graph",
        fingerprint="fp-1",
        status=status,
        labels=labels or {},
        annotations=annotations or {},
    )


def _make_hpa(name="my-hpa", namespace="production") -> MagicMock:
    """Helper to build a mock HorizontalPodAutoscaler with metadata."""
    hpa = MagicMock()
    hpa.metadata.name = name
    hpa.metadata.namespace = namespace
    hpa.metadata.labels = {"app": "test"}
    hpa.metadata.annotations = {"note": "hpa-annotation"}
    return hpa


class TestHPAAlertSubjectNamespace:
    """Test get_alert_subject() namespace handling for HPA alerts."""

    def test_hpa_with_alert_namespace_label(self):
        """When alert has a namespace label, subject should use HPA metadata namespace (preferred)."""
        alert = _make_alert(labels={
            "alertname": "HPAScalingLimited",
            "namespace": "from-label",
            "horizontalpodautoscaler": "my-hpa",
        })
        hpa = _make_hpa(name="my-hpa", namespace="from-hpa-metadata")
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=hpa, label_namespace="from-label")

        subject = event.get_alert_subject()

        assert subject.subject_type == FindingSubjectType.TYPE_HPA
        assert subject.name == "my-hpa"
        assert subject.namespace == "from-hpa-metadata"

    def test_hpa_without_alert_namespace_label_uses_hpa_metadata(self):
        """When alert lacks namespace label, subject should fall back to HPA metadata namespace."""
        alert = _make_alert(labels={
            "alertname": "HPAScalingLimited",
            "horizontalpodautoscaler": "my-hpa",
        })
        hpa = _make_hpa(name="my-hpa", namespace="hpa-ns")
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=hpa, label_namespace=None)

        subject = event.get_alert_subject()

        assert subject.subject_type == FindingSubjectType.TYPE_HPA
        assert subject.name == "my-hpa"
        assert subject.namespace == "hpa-ns"

    def test_hpa_metadata_namespace_none_falls_back_to_label_namespace(self):
        """When HPA metadata.namespace is None, fall back to alert's namespace label."""
        alert = _make_alert(labels={
            "alertname": "HPAScalingLimited",
            "namespace": "label-ns",
            "horizontalpodautoscaler": "my-hpa",
        })
        hpa = _make_hpa(name="my-hpa", namespace=None)
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=hpa, label_namespace="label-ns")

        subject = event.get_alert_subject()

        assert subject.subject_type == FindingSubjectType.TYPE_HPA
        assert subject.name == "my-hpa"
        assert subject.namespace == "label-ns"

    def test_no_hpa_object_uses_unresolved_fallback(self):
        """When no HPA object is loaded, subject falls back to unresolved default."""
        alert = _make_alert(labels={
            "alertname": "HPAScalingLimited",
            "horizontalpodautoscaler": "my-hpa",
        })
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=None, label_namespace=None)

        subject = event.get_alert_subject()

        assert subject.subject_type == FindingSubjectType.TYPE_NONE
        assert subject.name == "Unresolved"
        assert subject.namespace is None

    def test_no_hpa_object_with_label_namespace(self):
        """When no HPA object is loaded but namespace label exists, namespace comes from label."""
        alert = _make_alert(labels={
            "alertname": "HPAScalingLimited",
            "namespace": "label-ns",
            "horizontalpodautoscaler": "my-hpa",
        })
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=None, label_namespace="label-ns")

        subject = event.get_alert_subject()

        assert subject.subject_type == FindingSubjectType.TYPE_NONE
        assert subject.name == "Unresolved"
        assert subject.namespace == "label-ns"


class TestHPACreateDefaultFinding:
    """Test create_default_finding() propagates correct namespace for HPA alerts."""

    def test_default_finding_hpa_namespace(self):
        """create_default_finding should produce a Finding with correct HPA namespace."""
        alert = _make_alert(labels={
            "alertname": "HPAScalingLimited",
            "horizontalpodautoscaler": "my-hpa",
            "severity": "warning",
        })
        hpa = _make_hpa(name="my-hpa", namespace="hpa-ns")
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=hpa, label_namespace=None)

        finding = event.create_default_finding()

        assert finding.subject.subject_type == FindingSubjectType.TYPE_HPA
        assert finding.subject.name == "my-hpa"
        assert finding.subject.namespace == "hpa-ns"
        assert finding.aggregation_key == "HPAScalingLimited"
        assert finding.severity == FindingSeverity.LOW  # "warning" maps to LOW
        assert finding.add_silence_url is True

    def test_default_finding_hpa_resolved(self):
        """Resolved HPA alert should have [RESOLVED] prefix in title."""
        alert = _make_alert(
            labels={"alertname": "HPAScalingLimited", "horizontalpodautoscaler": "my-hpa"},
            status="resolved",
        )
        hpa = _make_hpa(name="my-hpa", namespace="hpa-ns")
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=hpa, label_namespace=None)

        finding = event.create_default_finding()

        assert finding.title.startswith("[RESOLVED]")


class TestHPASilenceURL:
    """Test get_prometheus_silence_url() includes namespace for HPA alerts."""

    def _make_hpa_finding(self, namespace="hpa-ns", hpa_name="my-hpa", silence_labels=None) -> Finding:
        """Helper to build a Finding that mimics an HPA alert."""
        subject = FindingSubject(
            name=hpa_name,
            subject_type=FindingSubjectType.TYPE_HPA,
            namespace=namespace,
        )
        return Finding(
            title="HPA Alert",
            aggregation_key="HPAScalingLimited",
            severity=FindingSeverity.LOW,
            source=FindingSource.PROMETHEUS,
            subject=subject,
            add_silence_url=True,
            silence_labels=silence_labels or {},
        )

    def test_silence_url_includes_namespace(self):
        """Silence URL should contain namespace parameter for HPA alerts."""
        finding = self._make_hpa_finding(namespace="production", hpa_name="my-hpa")

        url = finding.get_prometheus_silence_url(account_id="acc-123", cluster_name="cluster-1")

        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        assert params["namespace"] == ["production"]
        assert params["horizontalpodautoscaler"] == ["my-hpa"]
        assert params["alertname"] == ["HPAScalingLimited"]
        assert params["cluster"] == ["cluster-1"]
        assert params["account"] == ["acc-123"]
        assert params["referer"] == ["sink"]

    def test_silence_url_missing_namespace_when_none(self):
        """When namespace is None, silence URL should not include namespace param."""
        finding = self._make_hpa_finding(namespace=None, hpa_name="my-hpa")

        url = finding.get_prometheus_silence_url(account_id="acc-123", cluster_name="cluster-1")

        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        assert "namespace" not in params
        assert params["horizontalpodautoscaler"] == ["my-hpa"]

    def test_silence_url_after_create_default_finding_no_label_namespace(self):
        """
        End-to-end: HPA alert without namespace label -> create_default_finding -> silence URL
        should still contain namespace from HPA metadata.
        """
        alert = _make_alert(labels={
            "alertname": "HPAScalingLimited",
            "horizontalpodautoscaler": "my-hpa",
        })
        hpa = _make_hpa(name="my-hpa", namespace="restored-ns")
        event = PrometheusKubernetesAlert(alert=alert, alert_name="HPAScalingLimited", hpa=hpa, label_namespace=None)

        finding = event.create_default_finding()
        url = finding.get_prometheus_silence_url(account_id="acc-123", cluster_name="cluster-1")

        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        assert params["namespace"] == ["restored-ns"]
        assert params["horizontalpodautoscaler"] == ["my-hpa"]
