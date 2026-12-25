"""Audit frozen comprehension grades against the exact full-Wiki responses a reader saw."""

from __future__ import annotations

import hashlib
import importlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from ontopulse.core.wiki_links import linked_targets

Score = Annotated[int, Field(ge=0, le=2)]
Text = Annotated[str, Field(min_length=1)]
Counter = Callable[[str], int]


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Grade(_Entry):
    category: Text
    first: Score
    linked: Score
    reason: Text
    gap: Text | None = None
    # One-based index of first sufficient response, as identified by the grader.
    sufficient_at: int | None = Field(default=None, ge=1)


class _Read(_Entry):
    file: Text
    sha256: str | None = None
    questions: list[int] | None = None


class _Review(_Entry):
    rubric_sha256: str
    independent: bool
    critical_failure: bool
    violations: list[Text]
    undefined_terms: list[Text] | None = None
    grades: list[_Grade]
    reads: list[_Read] = Field(min_length=1)


def _measure(
    path: Path, reads: list[_Read], target: str, size: int, count: Counter | None
) -> dict[str, Any]:
    calls = []
    allowed: set[str] = set()
    pages: list[set[str]] = [set() for _ in range(size)]
    seen: dict[str, tuple[str, str | None]] = {}
    complete = True
    for i, read in enumerate(reads):
        snapshot = (path.parent / read.file).resolve()
        if not snapshot.is_relative_to(path.parent.resolve()):
            raise ValueError("Save response files under the review directory")
        data = snapshot.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if read.sha256 is not None and digest != read.sha256:
            raise ValueError(f"Changed response at call {i + 1}")
        raw = data.decode("utf-8")
        page = json.loads(raw)
        doc = page.get("primary_wiki") or {}
        name = page["target_name"]
        body = doc.get("content_markdown")
        if (
            not page.get("found")
            or doc.get("kind") != "wiki"
            or doc.get("status") != "published"
            or doc.get("is_stale")
            or page.get("reference_wikis")
            or "evidence" in page
            or not isinstance(body, str)
            or not body.strip()
        ):
            raise ValueError("Expected one current, full published Wiki per response")
        if i == 0:
            if name != target:
                raise ValueError("First response does not match rubric target")
            allowed = linked_targets(doc.get("source_anchors", []), body)
        elif name not in allowed and not (
            page.get("target_kind") == "operator" and name.split(".")[-1] in allowed
        ):
            raise ValueError(f"Uncited secondary target: {name}")
        version = (body, doc.get("content_hash"))
        if seen.setdefault(name, version) != version:
            raise ValueError(f"Article changed during test: {name}")
        if read.questions is not None:
            if not read.questions or any(q < 1 or q > size for q in read.questions):
                raise ValueError("Expected one-based question numbers")
            if i:
                for q in read.questions:
                    pages[q - 1].add(name)
        elif i:
            complete = False
        calls.append(
            {
                "target": name,
                "sha256": digest,
                "questions": read.questions,
                "body_chars": len(body),
                "response_chars": len(raw),
                "response_tokens": count(raw) if count else None,
            }
        )
    return {
        "calls": len(calls),
        "additional_articles": len(seen) - 1,
        "articles_per_question": [len(p) for p in pages] if complete else None,
        "body_chars": sum(c["body_chars"] for c in calls),
        "response_chars": sum(c["response_chars"] for c in calls),
        "response_tokens": sum(c["response_tokens"] for c in calls) if count else None,
        "reads": calls,
    }


def _score(
    path: Path, digest: str, target: str, size: int, count: Counter | None
) -> dict[str, Any]:
    review = _Review.model_validate_json(path.read_bytes())
    if review.rubric_sha256 != digest or len(review.grades) != size:
        raise ValueError("Frozen rubric digest or question count mismatch")
    cost = _measure(path, review.reads, target, size, count)
    groups: dict[str, dict[str, int]] = {}
    gaps: dict[str, list[int]] = {}
    for i, grade in enumerate(review.grades, start=1):
        if grade.sufficient_at and grade.sufficient_at > len(review.reads):
            raise ValueError(f"Question {i} cites an unobserved call")
        if grade.sufficient_at and grade.sufficient_at > 1:
            tagged = review.reads[grade.sufficient_at - 1].questions
            if tagged and i not in tagged:
                raise ValueError(f"Question {i} not associated with cited response")
        if len(review.reads) == 1 and grade.first != grade.linked:
            raise ValueError("Scores changed without any additional reading")
        if grade.gap:
            gaps.setdefault(grade.gap, []).append(i)
        group = groups.setdefault(grade.category, {"first": 0, "linked": 0, "maximum": 0})
        group["first"] += grade.first
        group["linked"] += grade.linked
        group["maximum"] += 2

    first = sum(g.first for g in review.grades)
    linked = sum(g.linked for g in review.grades)
    limit = size * 2
    per_question = cost["articles_per_question"]
    return {
        "first": first,
        "linked": linked,
        "maximum": limit,
        "categories": groups,
        "gaps": gaps,
        "grades": [g.model_dump() for g in review.grades],
        "critical_failure": review.critical_failure,
        "violations": review.violations,
        "undefined_terms": sorted(set(review.undefined_terms))
        if review.undefined_terms is not None
        else None,
        "independent": review.independent,
        "cost": cost,
        "goals": {
            "first_90pct": first / limit >= 0.90,
            "linked_95pct": linked / limit >= 0.95,
            "safe": not review.critical_failure,
            "reading_protocol": review.independent and not review.violations,
            "mean_extra_at_most_two": sum(per_question) <= size * 2
            if per_question is not None
            else None,
        },
    }


def review_wiki(
    rubric: Path, file: Path, previous: Path | None = None, tokenizer: str | None = None
) -> dict[str, Any]:
    """The rubric and path to each reviewed response stay local. Scoring is reviewer supplied."""
    frozen = rubric.read_bytes()
    digest = hashlib.sha256(frozen).hexdigest()
    key = json.loads(frozen)
    target, questions = key["target"], key["questions"]
    if not target or not isinstance(questions, list) or not questions:
        raise ValueError("Missing target or questions")
    count: Counter | None = None
    if tokenizer:
        try:
            encoding = importlib.import_module("tiktoken").get_encoding(tokenizer)
        except ImportError as exc:
            raise ValueError("Install optional tiktoken or omit --tokenizer") from exc

        def count_tokens(text: str) -> int:
            return len(encoding.encode_ordinary(text))

        count = count_tokens

    current = _score(file, digest, target, len(questions), count)
    result = {"target": target, "rubric_sha256": digest, "tokenizer": tokenizer, "current": current}
    if previous:
        old = _score(previous, digest, target, len(questions), count)
        if [g["category"] for g in old["grades"]] != [g["category"] for g in current["grades"]]:
            raise ValueError("Question category assignments differ")
        result["previous"] = old
        result["delta"] = {
            "first": current["first"] - old["first"],
            "linked": current["linked"] - old["linked"],
            **{
                k: current["cost"][k] - old["cost"][k]
                for k in (
                    "calls",
                    "additional_articles",
                    "body_chars",
                    "response_chars",
                    "response_tokens",
                )
                if current["cost"][k] is not None
            },
        }
    return result
