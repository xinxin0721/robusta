import json
from io import StringIO
from unittest.mock import patch

import pytest

from robusta.core.reporting import Finding
from robusta.core.reporting.blocks import FileBlock, MarkdownBlock
from robusta.core.sinks.file.file_sink import FileSink
from robusta.core.sinks.file.file_sink_params import (
    FileSinkConfigWrapper,
    FileSinkParms,
)


class MockRegistry:
    def get_global_config(self) -> dict:
        return {
            "account_id": "test-account",
            "cluster_name": "test-cluster",
            "signing_key": "test-key",
        }


@pytest.fixture()
def sink():
    config_wrapper = FileSinkConfigWrapper(
        file_sink=FileSinkParms(name="test_file_sink")
    )
    return FileSink(config_wrapper, MockRegistry())


def _capture_finding_json(sink, finding) -> dict:
    """Write a finding via the sink and return the parsed JSON output."""
    buf = StringIO()
    with patch("sys.stdout", buf):
        sink.write_finding(finding, platform_enabled=True)
    return json.loads(buf.getvalue())


class TestFileSinkPreservesEmptyEnrichments:
    """FileSink uses exclude_empty_parent=False so that enrichments whose
    blocks are all excluded (e.g. FileBlock) still appear as empty containers
    in the serialized output."""

    def test_enrichment_with_only_fileblocks_preserved(self, sink):
        """An enrichment containing only FileBlocks should serialize as an
        enrichment with an empty blocks list, not be removed entirely."""
        finding = Finding(
            title="test",
            aggregation_key="key1",
        )
        finding.add_enrichment(
            [FileBlock(filename="log.txt", contents=b"data")]
        )

        result = _capture_finding_json(sink, finding)

        assert "enrichments" in result
        assert len(result["enrichments"]) == 1
        assert result["enrichments"][0]["blocks"] == []

    def test_enrichment_with_multiple_fileblocks_preserved(self, sink):
        """Multiple FileBlocks in a single enrichment should still leave
        the enrichment present with an empty blocks list."""
        finding = Finding(
            title="test",
            aggregation_key="key2",
        )
        finding.add_enrichment([
            FileBlock(filename="a.bin", contents=b"aaa"),
            FileBlock(filename="b.bin", contents=b"bbb"),
        ])

        result = _capture_finding_json(sink, finding)

        assert len(result["enrichments"]) == 1
        assert result["enrichments"][0]["blocks"] == []

    def test_multiple_enrichments_all_fileblocks_preserved(self, sink):
        """Each enrichment that only contains FileBlocks should be preserved."""
        finding = Finding(
            title="test",
            aggregation_key="key3",
        )
        finding.add_enrichment(
            [FileBlock(filename="f1.txt", contents=b"1")]
        )
        finding.add_enrichment(
            [FileBlock(filename="f2.txt", contents=b"2")]
        )

        result = _capture_finding_json(sink, finding)

        assert len(result["enrichments"]) == 2
        assert result["enrichments"][0]["blocks"] == []
        assert result["enrichments"][1]["blocks"] == []

    def test_mixed_enrichment_keeps_non_fileblocks(self, sink):
        """An enrichment with both FileBlock and other blocks should keep
        the non-FileBlock blocks and drop only the FileBlocks."""
        finding = Finding(
            title="test",
            aggregation_key="key4",
        )
        finding.add_enrichment([
            MarkdownBlock(text="visible"),
            FileBlock(filename="hidden.bin", contents=b"x"),
        ])

        result = _capture_finding_json(sink, finding)

        assert len(result["enrichments"]) == 1
        blocks = result["enrichments"][0]["blocks"]
        assert len(blocks) == 1
        assert blocks[0]["text"] == "visible"

    def test_finding_with_no_enrichments(self, sink):
        """A finding with no enrichments should serialize with an empty list."""
        finding = Finding(
            title="test",
            aggregation_key="key5",
        )

        result = _capture_finding_json(sink, finding)

        assert result["enrichments"] == []
