import json
from io import StringIO
from unittest.mock import patch

import pytest

from robusta.core.reporting.base import Finding
from robusta.core.reporting.blocks import FileBlock, MarkdownBlock
from robusta.core.sinks.file.file_sink import FileSink
from robusta.core.sinks.file.file_sink_params import (
    FileSinkConfigWrapper,
    FileSinkParms,
)
from robusta.core.sinks.file.object_traverser import ObjectTraverser


# ---------------------------------------------------------------------------
# ObjectTraverser 直接测试
# ---------------------------------------------------------------------------

class TestObjectTraverserExcludeEmptyParent:
    """测试 exclude_empty_parent 参数被正确存储为布尔值而非 tuple。"""

    def test_exclude_empty_parent_false_stored_as_bool(self):
        """exclude_empty_parent=False 必须存储为 bool，不能变成 (False,)。"""
        traverser = ObjectTraverser(exclude_empty_parent=False)
        assert isinstance(traverser.exclude_empty_parent, bool)
        assert traverser.exclude_empty_parent is False

    def test_exclude_empty_parent_true_stored_as_bool(self):
        """exclude_empty_parent=True 必须存储为 bool，不能变成 (True,)。"""
        traverser = ObjectTraverser(exclude_empty_parent=True)
        assert isinstance(traverser.exclude_empty_parent, bool)
        assert traverser.exclude_empty_parent is True

    def test_exclude_empty_parent_default_stored_as_bool(self):
        """默认值也必须存储为 bool。"""
        traverser = ObjectTraverser()
        assert isinstance(traverser.exclude_empty_parent, bool)
        assert traverser.exclude_empty_parent is True

    def test_exclude_empty_parent_false_keeps_empty_dict(self):
        """exclude_empty_parent=False 时，即使所有子项被排除，父 dict 也应保留为空 {}。"""
        class Container:
            def __init__(self):
                self.items = {"a": FileBlock(filename="f.txt", contents=b"data")}

        traverser = ObjectTraverser(
            exclude_types=[FileBlock],
            exclude_empty_parent=False,
        )
        result = traverser.to_dictionary(Container())
        # items dict 内所有值都被排除，但 exclude_empty_parent=False 保留空容器
        assert "items" in result
        assert result["items"] == {}

    def test_exclude_empty_parent_true_removes_empty_dict(self):
        """exclude_empty_parent=True 时，所有子项被排除后父 dict 也应被移除。"""
        class Inner:
            def __init__(self):
                self.items = {"a": FileBlock(filename="f.txt", contents=b"data")}
                self.label = "x"  # 保留 Inner 自身不被整体 skip

        class Outer:
            def __init__(self):
                self.inner = Inner()
                self.name = "keep"

        traverser = ObjectTraverser(
            exclude_types=[FileBlock],
            exclude_empty_parent=True,
        )
        result = traverser.to_dictionary(Outer())
        # items 内所有值被排除 → items 本身也应被排除
        assert "items" not in result["inner"]

    def test_exclude_empty_parent_false_keeps_empty_list(self):
        """exclude_empty_parent=False 时，即使所有元素被排除，父 list 也应保留为空 []。"""
        class Container:
            def __init__(self):
                self.blocks = [FileBlock(filename="f.txt", contents=b"data")]

        traverser = ObjectTraverser(
            exclude_types=[FileBlock],
            exclude_empty_parent=False,
        )
        result = traverser.to_dictionary(Container())
        assert "blocks" in result
        assert result["blocks"] == []

    def test_exclude_empty_parent_true_removes_empty_list(self):
        """exclude_empty_parent=True 时，所有元素被排除后父 list 也应被移除。"""
        class Inner:
            def __init__(self):
                self.blocks = [FileBlock(filename="f.txt", contents=b"data")]
                self.label = "x"  # 保留 Inner 自身不被整体 skip

        class Outer:
            def __init__(self):
                self.inner = Inner()
                self.name = "keep"

        traverser = ObjectTraverser(
            exclude_types=[FileBlock],
            exclude_empty_parent=True,
        )
        result = traverser.to_dictionary(Outer())
        assert "blocks" not in result["inner"]

    def test_exclude_empty_parent_false_keeps_non_excluded_siblings(self):
        """exclude_empty_parent=False 时，混合场景中非排除项正常保留。"""
        class Container:
            def __init__(self):
                self.items = {
                    "kept": "hello",
                    "removed": FileBlock(filename="f.txt", contents=b"data"),
                }

        traverser = ObjectTraverser(
            exclude_types=[FileBlock],
            exclude_empty_parent=False,
        )
        result = traverser.to_dictionary(Container())
        assert result["items"] == {"kept": "hello"}


# ---------------------------------------------------------------------------
# FileSink 写出 finding 时保留空 enrichments 容器
# ---------------------------------------------------------------------------

class MockRegistry:
    def get_global_config(self) -> dict:
        return {
            "account_id": 12345,
            "cluster_name": "testcluster",
            "signing_key": "SiGnKeY",
        }


@pytest.fixture()
def file_sink():
    config_wrapper = FileSinkConfigWrapper(
        file_sink=FileSinkParms(name="file_sink"),
    )
    return FileSink(config_wrapper, MockRegistry())


class TestFileSinkEmptyEnrichments:
    """FileSink 序列化 Finding 时，enrichments 即使内部 block 全被排除也应保留为空容器。"""

    def test_finding_with_only_fileblock_enrichments_preserves_empty_list(self, file_sink):
        """当 enrichment 只包含 FileBlock 时，enrichments 列表应被保留为 []。"""
        finding = Finding(
            title="test finding",
            aggregation_key="test_key",
        )
        finding.add_enrichment(
            [FileBlock(filename="log.txt", contents=b"log data")]
        )

        output = StringIO()
        with patch("sys.stdout", output):
            file_sink.write_finding(finding, platform_enabled=False)

        written = json.loads(output.getvalue().strip())
        # enrichments 列表应存在（即使为空），不应被递归删除
        assert "enrichments" in written
        # enrichment 对象本身应存在，其 blocks 因 FileBlock 被排除而为空列表
        assert isinstance(written["enrichments"], list)
        assert len(written["enrichments"]) == 1
        enrichment = written["enrichments"][0]
        assert enrichment["blocks"] == []

    def test_finding_with_no_enrichments_preserves_empty_list(self, file_sink):
        """没有任何 enrichment 的 finding，enrichments 字段也应保留为 []。"""
        finding = Finding(
            title="test finding",
            aggregation_key="test_key",
        )

        output = StringIO()
        with patch("sys.stdout", output):
            file_sink.write_finding(finding, platform_enabled=False)

        written = json.loads(output.getvalue().strip())
        assert "enrichments" in written
        assert written["enrichments"] == []

    def test_finding_with_mixed_blocks_preserves_non_fileblock(self, file_sink):
        """混合 block 场景中，FileBlock 被排除而其他 block 保留。"""
        finding = Finding(
            title="test finding",
            aggregation_key="test_key",
        )
        finding.add_enrichment(
            [
                MarkdownBlock("important info"),
                FileBlock(filename="img.png", contents=b"\x89PNG"),
            ]
        )

        output = StringIO()
        with patch("sys.stdout", output):
            file_sink.write_finding(finding, platform_enabled=False)

        written = json.loads(output.getvalue().strip())
        enrichment = written["enrichments"][0]
        # MarkdownBlock 保留，FileBlock 排除
        assert len(enrichment["blocks"]) == 1
