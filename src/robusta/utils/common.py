import json
import re
from typing import List, Tuple, Union

from hikaru import DiffDetail, HikaruBase

# A path step: ("attr", name) for attribute access, ("key", name) for dict key,
# ("index", n) for list index.
PathStep = Tuple[str, Union[str, int]]

_PATH_TOKEN_RE = re.compile(
    r"""
    (?P<dot>\.)                           |  # dot separator
    (?P<bracket_key>\["([^"\\]|\\.)*"\])  |  # bracket with quoted key: ["some.key/with/slashes"]
    (?P<bracket_idx>\[\d+\])              |  # bracket with numeric index: [0]
    (?P<bare>[a-zA-Z_]\w*)                  # bare attribute name
""",
    re.VERBOSE,
)


def parse_field_path(path: str) -> List[PathStep]:
    """Parse a field path supporting mixed dot-notation and bracket-notation.

    Examples:
        >>> parse_field_path("metadata.generation")
        [('attr', 'metadata'), ('attr', 'generation')]
        >>> parse_field_path('metadata.annotations["kubectl.kubernetes.io/restartedAt"]')
        [('attr', 'metadata'), ('attr', 'annotations'), ('key', 'kubectl.kubernetes.io/restartedAt')]
        >>> parse_field_path("spec.containers[0].name")
        [('attr', 'spec'), ('attr', 'containers'), ('index', 0), ('attr', 'name')]
    """
    if not path:
        raise ValueError("Invalid field path: empty string")

    if path[-1] == ".":
        raise ValueError(f"Invalid field path {path!r}: trailing dot")

    steps: List[PathStep] = []
    pos = 0

    for m in _PATH_TOKEN_RE.finditer(path):
        if m.start() != pos:
            raise ValueError(
                f"Invalid field path {path!r}: unexpected character at position {pos}"
            )
        pos = m.end()

        if m.group("dot"):
            if not steps:
                raise ValueError(f"Invalid field path {path!r}: leading dot")
            continue
        elif m.group("bracket_key"):
            raw = m.group("bracket_key")
            # raw is ["key"] — extract the JSON-quoted key
            key = json.loads(raw[1:-1])  # strip [ and ], parse "...json string..."
            steps.append(("key", key))
        elif m.group("bracket_idx"):
            raw = m.group("bracket_idx")
            idx = int(raw[1:-1])  # strip [ and ]
            steps.append(("index", idx))
        elif m.group("bare"):
            steps.append(("attr", m.group("bare")))

    if pos != len(path):
        raise ValueError(
            f"Invalid field path {path!r}: unexpected character at position {pos}"
        )

    if not steps:
        raise ValueError(f"Invalid field path {path!r}: no valid tokens found")

    return steps


def _navigate_path(obj, steps: List[PathStep]):
    """Navigate through an object following a sequence of path steps."""
    current = obj
    for step_type, step_value in steps:
        if step_type == "attr":
            current = getattr(current, step_value)
        elif step_type == "key":
            current = current[step_value]
        elif step_type == "index":
            current = current[step_value]
    return current


def _clear_path(obj, steps: List[PathStep]):
    """Set the value at the given path to None (for attrs) or delete it (for dict keys)."""
    parent_steps = steps[:-1]
    last_step = steps[-1]

    parent = _navigate_path(obj, parent_steps) if parent_steps else obj

    step_type, step_value = last_step
    if step_type == "attr":
        setattr(parent, step_value, None)
    elif step_type == "key":
        if isinstance(parent, dict) and step_value in parent:
            del parent[step_value]
    elif step_type == "index":
        if isinstance(parent, list) and step_value < len(parent):
            parent[step_value] = None


# TODO: filter out all the managed fields crap
def is_matching_diff(diff_detail: DiffDetail, fields_to_monitor: List[str]) -> bool:
    return any(substring in diff_detail.formatted_path for substring in fields_to_monitor)


def duplicate_without_fields(obj: HikaruBase, omitted_fields: List[str]):
    """
    Duplicate a hikaru object, omitting the specified fields

    This is useful when you want to compare two versions of an object and first "cleanup" fields that shouldn't be
    compared.

    Field paths support dot-notation and bracket-notation:
        - ``"metadata.generation"`` (dot-separated attribute path)
        - ``'metadata.annotations["kubectl.kubernetes.io/restartedAt"]'`` (bracket key for dict access)
        - ``"spec.containers[0].name"`` (bracket index for list access)

    :param HikaruBase obj: A kubernetes object
    :param List[str] omitted_fields: List of field paths to be omitted.
    """
    if obj is None:
        return None

    if not omitted_fields:
        return obj

    duplication = obj.dup()

    for field_name in omitted_fields:
        try:
            steps = parse_field_path(field_name)
            _clear_path(duplication, steps)
        except Exception:
            pass  # in case the field doesn't exist on this object

    return duplication
