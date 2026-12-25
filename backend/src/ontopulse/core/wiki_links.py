"""Exact, non-recursive references stored with a Concept Wiki."""

from __future__ import annotations

import re
from collections.abc import Iterable


def cited(anchors: Iterable[str], kind: str) -> set[str]:
    prefix = kind + ":"
    return {
        a[len(prefix) :].strip()
        for a in anchors
        if isinstance(a, str) and a.startswith(prefix) and a[len(prefix) :].strip()
    }


def linked_targets(anchors: Iterable[str], body: str) -> set[str]:
    # Older articles put exact CLI names in inline code spans.
    links = cited(anchors, "wiki")
    return links or set(re.findall(r"`([A-Za-z]\w*(?:\.\w+)?)`", body))
