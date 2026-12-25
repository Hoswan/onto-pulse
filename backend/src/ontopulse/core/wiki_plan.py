"""Plan self-contained object articles from a baseline or unified proposal."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ontopulse.core.wiki_links import cited


def wiki_plan(items: list[dict[str, Any]], target: str | None = None) -> dict[str, Any]:
    """Expose dependencies and likely omissions. A mention alone cannot prove understanding."""
    objects: dict[str, str] = {}
    labels: dict[str, str] = {}
    edges: dict[str, list[tuple[str, str]]] = defaultdict(list)
    roles: dict[str, list[dict[str, str]]] = defaultdict(list)
    topics: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    articles: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rules: dict[str, str] = {}
    aliases: dict[str, list[str]] = {}
    for item in items:
        p = item.get("payload") or {}
        kind = item.get("entity_kind")
        name = p.get("name", "")
        if kind == "class" and name:
            objects[name] = item.get("domain_tag") or p.get("domain_tag") or ""
            labels[name] = p.get("display_name") or name
            aliases[name] = p.get("aliases") or []
        elif kind == "relation":
            a, b = p.get("source_class_name"), p.get("target_class_name")
            if a and b:
                role = {"name": name, "from": a, "to": b, "role": p.get("display_name") or name}
                roles[a].append(role)
                edges[a].append((b, name))
                if b != a:
                    roles[b].append(role)
                    edges[b].append((a, name))
        elif kind in {"metric", "rule", "action", "operator", "conflict"}:
            owner = p.get("target_class_name") or p.get("bound_class_name")
            if owner:
                topics[owner][kind].add(name or p.get("title", ""))
            if kind == "rule":
                rules[name] = p.get("description") or ""
        elif kind in {"wiki", "playbook"}:
            for binding in p.get("bindings", []):
                if binding.get("target_kind") != "object":
                    continue
                key = binding["target_name"]
                if kind == "playbook":
                    topics[key][kind].add(p.get("title") or name)
                elif binding.get("binding_role", "primary_wiki") == "primary_wiki":
                    articles[key].append(p)

    result = []
    for name, domain in objects.items():
        if target and target.casefold() not in (name.casefold(), labels[name].casefold()):
            continue
        adjacent = {other for other, _ in edges[name]}
        domains = {objects[n] for n in adjacent if objects.get(n) and objects[n] != domain}
        bound = {k: sorted(v) for k, v in sorted(topics[name].items())}
        # Count independent sources of decisions, including the roles on each edge.
        score = len(edges[name]) + len(domains) + sum(len(v) for v in bound.values())
        pages = articles[name]
        article = pages[0] if pages else {}
        text = article.get("content_markdown", "")
        anchors = article.get("source_anchors") or []
        dependencies = cited(anchors, "rule")
        linked = cited(anchors, "wiki")
        adjacent_rules = {
            n: sorted(topics[n]["rule"]) for n in sorted(adjacent) if topics[n].get("rule")
        }
        missing = sorted(n for n in adjacent if n not in text and labels.get(n, n) not in text)
        issues = []
        if not text.strip():
            issues.append("missing_article")
        if len(pages) > 1:
            issues.append("multiple_primary_articles")
        if missing:
            issues.append("check_missing_terms")
        if not any(
            isinstance(a, str) and a.strip() and not a.startswith(("rule:", "wiki:"))
            for a in anchors
        ):
            issues.append("missing_source")
        known_terms = {n: labels.get(n, n) for n in sorted(adjacent)}
        # Keep the full plan small. For one article expose the original terminology verbatim.
        detail = {}
        if target:
            related = dependencies.union(bound.get("rule", []), *adjacent_rules.values())
            detail = {
                "rule_wording": {r: rules[r] for r in sorted(related) if rules.get(r)},
                "aliases": {n: aliases[n] for n in sorted(adjacent | {name}) if aliases.get(n)},
            }
        result.append(
            {
                "target": name,
                "label": labels[name],
                "domain": domain,
                "priority": score,
                "other_domains": sorted(domains),
                "terms": known_terms,
                "relations": sorted(r for _, r in edges[name]),
                "roles": sorted(roles[name], key=lambda role: role["name"]),
                "bound": bound,
                "neighbor_rules_to_review": adjacent_rules,
                "uncited_local_rules": sorted(set(bound.get("rule", [])) - dependencies),
                "unlinked_neighbors": sorted(adjacent - linked),
                "rule_dependencies": sorted(dependencies),
                "rules_outside_file": sorted(dependencies - rules.keys()),
                **detail,
                "missing_terms": missing,
                "issues": issues,
            }
        )
    if not result:
        raise ValueError(f"No matching object in this baseline or proposal: {target or '*'}")
    result.sort(key=lambda row: (-row["priority"], row["target"]))
    return {
        "ok": not any(row["issues"] for row in result),
        "objects": result,
        "scope": "Structural prompts only. Verify definitions, decisions and permissions with a reader.",
    }
