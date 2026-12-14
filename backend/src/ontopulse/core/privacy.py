"""Data minimization applied before profiling results reach storage or a consumer."""

import re
from typing import Any

_SENSITIVE = re.compile(
    r"phone|mobile|email|address|id_card|ssn|password|secret|token|身份证|手机号|邮箱", re.I
)
_ENUM = re.compile(
    r"(?:^|_)(status|state|type|kind|tier|category|stage|level|mode|channel|role|flag|is_deleted)$",
    re.I,
)


def sensitive(key: str) -> bool:
    return bool(_SENSITIVE.search(key))


def clean_record(value: Any, denied: set[str]) -> Any:
    if isinstance(value, dict):
        return {
            k: clean_record(v, denied)
            for k, v in value.items()
            if k.lower() not in denied and not sensitive(k)
        }
    if isinstance(value, list):
        return [clean_record(x, denied) for x in value]
    return value


def profile_values(name: str, scope: dict[str, Any]) -> bool:
    return (
        not sensitive(name)
        and scope.get("profile_values", "enums") != "none"
        and bool(_ENUM.search(name) or name in scope.get("enum_columns", []))
    )


def retained_stats(name: str, stats: dict[str, Any], scope: dict[str, Any]) -> dict[str, Any]:
    if not profile_values(name, scope):
        return {
            k: v
            for k, v in stats.items()
            if k
            not in {
                "top_values",
                "samples",
                "sample_values",
                "min",
                "max",
                "min_value",
                "max_value",
            }
        }
    return stats
