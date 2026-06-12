"""Regression tests for HPA namespace handling in PrometheusKubernetesAlert.

When a Prometheus alert carries only a ``horizontalpodautoscaler`` label and no
``namespace`` label, the HPA branch of ``get_alert_subject()`` must populate
the subject namespace from ``hpa.metadata.namespace``.  Without this, silence
URLs and sink details are missing the namespace.
"""

from datetime import datetime
from urllib.parse import parse_qs, urlparse

from hikaru.model.rel_1_26 import HorizontalPodAutoscaler, ObjectMeta

from robusta.core.reporting.consts import FindingSubjectType
from robusta.integrations.prometheus.models import PrometheusAlert, PrometheusKubernetesAlert


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_alert(**label_overrides):
    labels = {"alertname": "HPAMaxedOut", "severity": "warning"}
    labels.update(label_overrides)
    return PrometheusAlert(
        endsAt=datetime(2099, 1, 1),
        generatorURL="http://prometheus:9090/graph",
        startsAt=datetime(2024, 1, 1),
        fingerprint="abc123",
        status="firing",
        labels=labels,
        annotations={"description": "HPA is maxed out"},
    )


def _make_hpa(name, namespace, labels=None, annotations=None):
    return HorizontalPodAutoscaler(
        metadata=ObjectMeta(
            name=name,
            namespace=namespace,
            labels=labels or {},
            annotations=annotations or {},
        ),
    )


# ---------------------------------------------------------------------------
# get_alert_subject – namespace resolution
# ---------------------------------------------------------------------------

def test_hpa_subject_namespace_from_metadata():
    """HPA branch uses hpa.metadata.namespace when alert has no namespace label."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="my-hpa"),
        alert_name="HPAMaxedOut",
        label_namespace=None,
    )
    event.hpa = _make_hpa("my-hpa", "monitoring")

    subject = event.get_alert_subject()
    assert subject.namespace == "monitoring"
    assert subject.name == "my-hpa"
    assert subject.subject_type == FindingSubjectType.TYPE_HPA


def test_hpa_metadata_namespace_overrides_label_namespace():
    """HPA metadata.namespace takes precedence over the alert's namespace label."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="my-hpa", namespace="default"),
        alert_name="HPAMaxedOut",
        label_namespace="default",
    )
    event.hpa = _make_hpa("my-hpa", "production")

    subject = event.get_alert_subject()
    assert subject.namespace == "production"


def test_no_hpa_object_uses_unresolved_with_label_namespace():
    """Without an HPA object the subject stays 'Unresolved' and keeps label_namespace."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="missing-hpa"),
        alert_name="HPAMaxedOut",
        label_namespace="kube-system",
    )
    # event.hpa is None by default

    subject = event.get_alert_subject()
    assert subject.name == "Unresolved"
    assert subject.namespace == "kube-system"


def test_no_hpa_no_namespace_label():
    """Without HPA and without namespace label, namespace is None."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="missing-hpa"),
        alert_name="HPAMaxedOut",
        label_namespace=None,
    )

    subject = event.get_alert_subject()
    assert subject.name == "Unresolved"
    assert subject.namespace is None


# ---------------------------------------------------------------------------
# create_default_finding – namespace propagation
# ---------------------------------------------------------------------------

def test_create_default_finding_includes_hpa_namespace():
    """create_default_finding() produces a Finding whose subject carries the HPA namespace."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="my-hpa"),
        alert_name="HPAMaxedOut",
        label_namespace=None,
    )
    event.hpa = _make_hpa("my-hpa", "monitoring")

    finding = event.create_default_finding()
    assert finding.subject.namespace == "monitoring"
    assert finding.subject.name == "my-hpa"
    assert finding.subject.subject_type == FindingSubjectType.TYPE_HPA


def test_create_default_finding_no_hpa_stays_unresolved():
    """Without an HPA object, the finding subject is Unresolved."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="missing-hpa"),
        alert_name="HPAMaxedOut",
        label_namespace=None,
    )

    finding = event.create_default_finding()
    assert finding.subject.name == "Unresolved"
    assert finding.subject.namespace is None


# ---------------------------------------------------------------------------
# Silence URL – namespace included
# ---------------------------------------------------------------------------

def test_silence_url_includes_hpa_namespace():
    """The silence URL must contain the namespace from HPA metadata."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="my-hpa"),
        alert_name="HPAMaxedOut",
        label_namespace=None,
    )
    event.hpa = _make_hpa("my-hpa", "monitoring")

    finding = event.create_default_finding()
    url = finding.get_prometheus_silence_url("account-123", "my-cluster")
    params = parse_qs(urlparse(url).query)

    assert params["namespace"] == ["monitoring"]
    assert params["horizontalpodautoscaler"] == ["my-hpa"]
    assert params["alertname"] == ["HPAMaxedOut"]


def test_silence_url_no_namespace_when_hpa_missing():
    """Without an HPA object and no namespace label, the URL should omit namespace."""
    event = PrometheusKubernetesAlert(
        alert=_make_alert(horizontalpodautoscaler="missing-hpa"),
        alert_name="HPAMaxedOut",
        label_namespace=None,
    )

    finding = event.create_default_finding()
    url = finding.get_prometheus_silence_url("account-123", "my-cluster")
    params = parse_qs(urlparse(url).query)

    assert "namespace" not in params
