from unittest.mock import MagicMock

import pytest

from robusta.core.reporting import FindingSubject
from robusta.core.reporting.base import Enrichment, Finding, FindingSeverity
from robusta.core.reporting.blocks import HeaderBlock, MarkdownBlock
from robusta.core.sinks.opsgenie.opsgenie_sink import OpsGenieSink
from robusta.core.sinks.opsgenie.opsgenie_sink_params import OpsGenieSinkConfigWrapper, OpsGenieSinkParams
from robusta.core.sinks.sink_base import SinkBase


def create_finding(labels=None, annotations=None):
    """Helper function to create a finding with customizable labels and annotations."""
    return Finding(
        title="Test Finding",
        description="Test Description",
        severity=FindingSeverity.HIGH,
        aggregation_key="test",
        subject=FindingSubject(
            name="test-pod",
            namespace="test-namespace",
            node="test-node",
            labels=labels or {},
            annotations=annotations or {},
        ),
    )


def create_sink(teams=None, default_team=None, tags=None, extra_details_labels=False, detail_fields=None):
    """Helper function to create an OpsGenie sink with customizable parameters."""
    config = OpsGenieSinkParams(
        name="sink",
        api_key="test-key",
        teams=teams or [],
        default_team=default_team,
        tags=tags or [],
        extra_details_labels=extra_details_labels,
        detail_fields=detail_fields,
    )
    return OpsGenieSink(
        OpsGenieSinkConfigWrapper(opsgenie_sink=config),
        MagicMock(),
    )


def test_get_teams_with_labels():
    sink = create_sink(teams=["$labels.team", "$annotations.owner"], default_team="default-team")
    finding = create_finding(labels={"team": "backend-team", "environment": "prod"}, annotations={"owner": "ops-team"})
    teams = sink._OpsGenieSink__get_teams(finding)
    assert set(teams) == {"backend-team", "ops-team"}


def test_get_teams_without_labels():
    sink = create_sink(teams=["$labels.team", "$annotations.owner"], default_team="default-team")
    finding = create_finding()
    teams = sink._OpsGenieSink__get_teams(finding)
    assert teams == ["default-team"]


def test_get_teams_with_missing_label():
    sink = create_sink(teams=["$labels.team", "$annotations.owner"], default_team="default-team")
    finding = create_finding(labels={"environment": "prod"}, annotations={"owner": "ops-team"})  # missing team label
    teams = sink._OpsGenieSink__get_teams(finding)
    assert teams == ["default-team", "ops-team"]


def test_get_teams_with_missing_annotation():
    sink = create_sink(teams=["$labels.team", "$annotations.owner"], default_team="default-team")
    finding = create_finding(
        labels={"team": "backend-team", "environment": "prod"}, annotations={}  # missing owner annotation
    )
    teams = sink._OpsGenieSink__get_teams(finding)
    assert teams == ["backend-team", "default-team"]


def test_get_teams_no_default_team():
    sink = create_sink(teams=["$labels.team", "$annotations.owner"])
    finding = create_finding()
    teams = sink._OpsGenieSink__get_teams(finding)
    assert teams == []


def test_get_teams_static_teams():
    sink = create_sink(teams=["static-team-1", "static-team-2"])
    finding = create_finding(labels={"team": "backend-team", "environment": "prod"}, annotations={"owner": "ops-team"})
    teams = sink._OpsGenieSink__get_teams(finding)
    assert set(teams) == {"static-team-1", "static-team-2"}


def test_get_teams_duplicate_teams():
    sink = create_sink(teams=["$labels.team", "$annotations.owner"], default_team="default-team")
    finding = create_finding(labels={"team": "backend-team", "environment": "prod"}, annotations={"owner": "ops-team"})
    teams = sink._OpsGenieSink__get_teams(finding)
    assert len(teams) == len(set(teams))


class TestOpsGenieSink:
    def test___enrichments_as_text(self):
        enrichments = [
            Enrichment(blocks=[HeaderBlock("header"), MarkdownBlock("a")]),
            Enrichment(blocks=[MarkdownBlock("*b*")]),
        ]
        assert (
            OpsGenieSink._OpsGenieSink__enrichments_as_text(enrichments)
            == "<strong>header</strong>\n<p>a</p>\n---\n<p><b>b</b></p>\n"
        )

    def test_static_team_routing(self):
        """Test that static team names are used directly without template processing"""
        sink = create_sink(teams=["static-team"])
        finding = create_finding()
        teams = sink._OpsGenieSink__get_teams(finding)
        assert teams == ["static-team"]

    def test_dynamic_team_routing(self):
        """Test that dynamic team routing works with labels"""
        sink = create_sink(teams=["$labels.team"])
        finding = create_finding(labels={"team": "backend-team"})
        teams = sink._OpsGenieSink__get_teams(finding)
        assert teams == ["backend-team"]

    def test_mixed_team_routing(self):
        """Test that both static and dynamic teams work together"""
        sink = create_sink(teams=["static-team", "$labels.team"])
        finding = create_finding(labels={"team": "backend-team"})
        teams = sink._OpsGenieSink__get_teams(finding)
        assert set(teams) == {"static-team", "backend-team"}

    def test_default_team_fallback(self):
        """Test that default team is used when template fails to resolve"""
        sink = create_sink(teams=["$labels.team"], default_team="fallback-team")
        finding = create_finding()
        teams = sink._OpsGenieSink__get_teams(finding)
        assert teams == ["fallback-team"]

    def test_annotation_based_routing(self):
        """Test that annotations can be used for team routing"""
        sink = create_sink(teams=["$annotations.owner"])
        finding = create_finding(annotations={"owner": "team-a"})
        teams = sink._OpsGenieSink__get_teams(finding)
        assert teams == ["team-a"]

    def test_no_teams_without_default(self):
        """Test that no teams are returned when template fails and no default team"""
        sink = create_sink(teams=["$labels.team"])
        finding = create_finding()
        teams = sink._OpsGenieSink__get_teams(finding)
        assert teams == []

    def test_duplicate_teams(self):
        """Test that duplicate team names are handled correctly"""
        sink = create_sink(teams=["$labels.team", "$labels.team"])
        finding = create_finding(labels={"team": "backend-team"})
        teams = sink._OpsGenieSink__get_teams(finding)
        assert teams == ["backend-team"]  # Duplicates should be removed


class TestToDetails:
    """Tests for __to_details with extra_details_labels and detail_fields."""

    BUILTIN_KEYS = {"Resource", "Cluster", "Namespace", "Node", "Source"}

    def _get_details(self, sink, finding):
        return sink._OpsGenieSink__to_details(finding)

    def test_builtin_keys_always_present(self):
        """Built-in keys are present even with no extra config."""
        sink = create_sink()
        finding = create_finding()
        details = self._get_details(sink, finding)
        assert set(details.keys()) == self.BUILTIN_KEYS

    def test_extra_details_labels_adds_all_labels(self):
        """extra_details_labels=True adds all subject labels (legacy behavior)."""
        sink = create_sink(extra_details_labels=True)
        finding = create_finding(
            labels={"team": "backend", "env": "prod"},
            annotations={"runbook": "https://wiki/runbook"},
        )
        details = self._get_details(sink, finding)
        assert details["team"] == "backend"
        assert details["env"] == "prod"
        # annotations are NOT included in legacy mode
        assert "runbook" not in details

    def test_detail_fields_labels_and_annotations(self):
        """detail_fields picks only the specified labels and annotations."""
        sink = create_sink(detail_fields=["labels.team", "labels.env", "annotations.runbook"])
        finding = create_finding(
            labels={"team": "backend", "env": "prod", "app": "api"},
            annotations={"runbook": "https://wiki/runbook", "owner": "sre"},
        )
        details = self._get_details(sink, finding)
        assert details["team"] == "backend"
        assert details["env"] == "prod"
        assert details["runbook"] == "https://wiki/runbook"
        # not in allow-list → excluded
        assert "app" not in details
        assert "owner" not in details

    def test_detail_fields_missing_fields_skipped(self):
        """Fields in allow-list but absent from the subject are silently skipped."""
        sink = create_sink(detail_fields=["labels.team", "labels.missing", "annotations.gone"])
        finding = create_finding(labels={"team": "backend"})
        details = self._get_details(sink, finding)
        assert details["team"] == "backend"
        assert "missing" not in details
        assert "gone" not in details

    def test_detail_fields_builtin_key_not_overwritten(self):
        """Labels/annotations matching built-in keys do not overwrite them."""
        sink = create_sink(detail_fields=["labels.Resource", "annotations.Cluster"])
        finding = create_finding(
            labels={"Resource": "should-not-appear"},
            annotations={"Cluster": "should-not-appear"},
        )
        details = self._get_details(sink, finding)
        assert details["Resource"] == "test-pod"  # built-in value kept
        assert details["Cluster"] != "should-not-appear"

    def test_detail_fields_builtin_key_case_insensitive(self):
        """Case-insensitive collision with built-in keys is prevented."""
        sink = create_sink(detail_fields=["labels.resource", "labels.namespace"])
        finding = create_finding(
            labels={"resource": "evil", "namespace": "evil"},
        )
        details = self._get_details(sink, finding)
        assert details["Resource"] == "test-pod"
        assert details["Namespace"] == "test-namespace"
        assert "resource" not in details
        assert "namespace" not in details

    def test_detail_fields_empty_list(self):
        """An empty allow-list adds no extra fields."""
        sink = create_sink(detail_fields=[])
        finding = create_finding(labels={"team": "backend"})
        details = self._get_details(sink, finding)
        assert set(details.keys()) == self.BUILTIN_KEYS

    def test_detail_fields_overrides_extra_details_labels(self):
        """When detail_fields is set, extra_details_labels is ignored."""
        sink = create_sink(extra_details_labels=True, detail_fields=["labels.team"])
        finding = create_finding(labels={"team": "backend", "env": "prod"})
        details = self._get_details(sink, finding)
        assert details["team"] == "backend"
        assert "env" not in details  # extra_details_labels would have added this

    def test_detail_fields_annotations_only(self):
        """Allow-list with only annotations works correctly."""
        sink = create_sink(detail_fields=["annotations.runbook"])
        finding = create_finding(
            labels={"team": "backend"},
            annotations={"runbook": "https://wiki/runbook"},
        )
        details = self._get_details(sink, finding)
        assert details["runbook"] == "https://wiki/runbook"
        assert "team" not in details

    def test_detail_fields_invalid_prefix_ignored(self):
        """Entries without labels./annotations. prefix are silently ignored."""
        sink = create_sink(detail_fields=["team", "foo.bar", "labels.env"])
        finding = create_finding(labels={"env": "prod", "team": "backend"})
        details = self._get_details(sink, finding)
        assert details["env"] == "prod"
        assert "team" not in details  # "team" without prefix is ignored
