import pytest

from robusta.core.sinks.file.object_traverser import ObjectTraverser


class Dummy:
    """Simple test object with a __dict__."""
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)


class ExcludedType:
    """A type that will be excluded by ObjectTraverser."""
    pass


# ---------------------------------------------------------------------------
# exclude_empty_parent=True (default): empty parents are removed
# ---------------------------------------------------------------------------

class TestExcludeEmptyParentTrue:
    def setup_method(self):
        self.traverser = ObjectTraverser(
            exclude_types=[ExcludedType],
            exclude_empty_parent=True,
        )

    def test_dict_all_excluded_is_skipped(self):
        """When every value in a nested dict is excluded, that key is skipped."""
        parent = Dummy(name="keep", items={"a": ExcludedType(), "b": ExcludedType()})
        result = self.traverser.to_dictionary(parent)
        assert "items" not in result
        assert result["name"] == "keep"

    def test_list_all_excluded_is_skipped(self):
        """When every element in a nested list is excluded, that key is skipped."""
        parent = Dummy(name="keep", items=[ExcludedType(), ExcludedType()])
        result = self.traverser.to_dictionary(parent)
        assert "items" not in result
        assert result["name"] == "keep"

    def test_dict_partial_excluded_preserves_remaining(self):
        """When only some values are excluded, remaining ones are preserved."""
        parent = Dummy(items={"keep": "value", "drop": ExcludedType()})
        result = self.traverser.to_dictionary(parent)
        assert result["items"] == {"keep": "value"}

    def test_list_partial_excluded_preserves_remaining(self):
        """When only some elements are excluded, remaining ones are preserved."""
        parent = Dummy(items=["keep", ExcludedType()])
        result = self.traverser.to_dictionary(parent)
        assert result["items"] == ["keep"]


# ---------------------------------------------------------------------------
# exclude_empty_parent=False: empty parents are preserved
# ---------------------------------------------------------------------------

class TestExcludeEmptyParentFalse:
    def setup_method(self):
        self.traverser = ObjectTraverser(
            exclude_types=[ExcludedType],
            exclude_empty_parent=False,
        )

    def test_dict_all_excluded_preserves_empty_dict(self):
        """Even when every value is excluded, the parent dict is kept as {}."""
        parent = Dummy(items={"a": ExcludedType(), "b": ExcludedType()})
        result = self.traverser.to_dictionary(parent)
        assert "items" in result
        assert result["items"] == {}

    def test_list_all_excluded_preserves_empty_list(self):
        """Even when every element is excluded, the parent list is kept as []."""
        parent = Dummy(items=[ExcludedType(), ExcludedType()])
        result = self.traverser.to_dictionary(parent)
        assert "items" in result
        assert result["items"] == []

    def test_dict_partial_excluded_preserves_remaining(self):
        parent = Dummy(items={"keep": "value", "drop": ExcludedType()})
        result = self.traverser.to_dictionary(parent)
        assert result["items"] == {"keep": "value"}

    def test_list_partial_excluded_preserves_remaining(self):
        parent = Dummy(items=["keep", ExcludedType()])
        result = self.traverser.to_dictionary(parent)
        assert result["items"] == ["keep"]

    def test_nested_all_excluded_preserves_structure(self):
        """Nested containers with all-excluded children are preserved as empty."""
        parent = Dummy(
            outer=[
                Dummy(inner=[ExcludedType()]),
                Dummy(inner=[ExcludedType()]),
            ]
        )
        result = self.traverser.to_dictionary(parent)
        assert "outer" in result
        assert len(result["outer"]) == 2
        assert result["outer"][0]["inner"] == []
        assert result["outer"][1]["inner"] == []


# ---------------------------------------------------------------------------
# exclude_patterns
# ---------------------------------------------------------------------------

class TestExcludePatterns:
    def test_pattern_excludes_matching_paths(self):
        traverser = ObjectTraverser(exclude_patterns=[r"^\.secret$"])
        obj = Dummy(secret="hidden", visible="shown")
        result = traverser.to_dictionary(obj)
        assert "secret" not in result
        assert result["visible"] == "shown"


# ---------------------------------------------------------------------------
# Basic type handling
# ---------------------------------------------------------------------------

class TestTypeHandling:
    def setup_method(self):
        self.traverser = ObjectTraverser()

    def test_primitives(self):
        obj = Dummy(i=42, f=3.14, s="hello", b=True, n=None)
        result = self.traverser.to_dictionary(obj)
        assert result == {"i": 42, "f": 3.14, "s": "hello", "b": True, "n": None}

    def test_bytes_converted_to_str(self):
        obj = Dummy(data=b"raw")
        result = self.traverser.to_dictionary(obj)
        assert result["data"] == str(b"raw")

    def test_nested_object(self):
        inner = Dummy(x=1)
        outer = Dummy(child=inner)
        result = self.traverser.to_dictionary(outer)
        assert result == {"child": {"x": 1}}


# ---------------------------------------------------------------------------
# Regression: exclude_empty_parent must be stored as bool, not tuple
# ---------------------------------------------------------------------------

class TestExcludeEmptyParentStorage:
    def test_false_is_stored_as_bool(self):
        t = ObjectTraverser(exclude_empty_parent=False)
        assert t.exclude_empty_parent is False
        assert not isinstance(t.exclude_empty_parent, tuple)

    def test_true_is_stored_as_bool(self):
        t = ObjectTraverser(exclude_empty_parent=True)
        assert t.exclude_empty_parent is True
        assert not isinstance(t.exclude_empty_parent, tuple)
