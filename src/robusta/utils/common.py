import re
from typing import List, Optional, Tuple

from hikaru import DiffDetail, HikaruBase


# TODO: filter out all the managed fields crap
def is_matching_diff(diff_detail: DiffDetail, fields_to_monitor: List[str]) -> bool:
    return any(substring in diff_detail.formatted_path for substring in fields_to_monitor)


def parse_field_path(field_name: str) -> Tuple[List[str], Optional[str]]:
    """
    Parse a field path that may contain bracket key syntax for dict keys.

    Bracket key syntax allows targeting dict keys that contain dots or slashes,
    such as Kubernetes annotation keys.

    Examples:
        "metadata.generation" -> (["metadata", "generation"], None)
        'metadata.annotations["kubectl.kubernetes.io/restartedAt"]' -> (["metadata", "annotations"], "kubectl.kubernetes.io/restartedAt")

    :returns: (field_parts, bracket_key) where bracket_key is None for simple dot paths
    """
    bracket_match = re.search(r'\["([^"]+)"\]$|\[\'([^\']+)\'\]$', field_name)
    if bracket_match:
        bracket_key = bracket_match.group(1) or bracket_match.group(2)
        prefix = field_name[:bracket_match.start()].rstrip(".")
        field_parts = prefix.split(".")
        return field_parts, bracket_key
    return field_name.split("."), None


def duplicate_without_fields(obj: HikaruBase, omitted_fields: List[str]):
    """
    Duplicate a hikaru object, omitting the specified fields

    This is useful when you want to compare two versions of an object and first "cleanup" fields that shouldn't be
    compared.

    :param HikaruBase obj: A kubernetes object
    :param List[str] omitted_fields: List of fields to be omitted. Supports two formats:
                                     - Dot-separated paths: ["status", "metadata.generation"]
                                     - Bracket key syntax for dict keys with dots/slashes:
                                       ['metadata.annotations["kubectl.kubernetes.io/restartedAt"]']
    """
    if obj is None:
        return None

    if not omitted_fields:
        return obj

    duplication = obj.dup()

    for field_name in omitted_fields:
        field_parts, bracket_key = parse_field_path(field_name)
        try:
            if bracket_key is not None:
                if len(field_parts) > 1:
                    parent_obj = duplication.object_at_path(field_parts[:-1])
                else:
                    parent_obj = duplication
                dict_obj = getattr(parent_obj, field_parts[-1])
                if isinstance(dict_obj, dict) and bracket_key in dict_obj:
                    del dict_obj[bracket_key]
            else:
                if len(field_parts) > 1:
                    parent_obj = duplication.object_at_path(field_parts[:-1])
                else:
                    parent_obj = duplication
                setattr(parent_obj, field_parts[-1], None)
        except Exception:
            pass  # in case the field doesn't exist on this object

    return duplication
