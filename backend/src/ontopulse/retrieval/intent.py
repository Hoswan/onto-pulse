"""Conservative routing shared by the desk, CLI and MCP. All constraints must bind."""

import re
from datetime import date, timedelta
from typing import Any

import sqlglot
from sqlalchemy import select
from sqlglot import exp
from sqlglot.errors import SqlglotError

from ontopulse.models.orm import Ontology

Row = dict[str, Any]
IDENT = re.compile(r"^[a-zA-Z_]\w*$", re.ASCII)


def clarify(reason: str, choices: list[str] | None = None) -> Row:
    return dict(
        ok=False,
        incomplete=True,
        tier="clarification",
        resolution="clarify",
        answer=reason,
        choices=choices or [],
        data=[],
        fast_path=False,
        trace=[],
        citations=[],
    )


def canonical(text: str) -> str:
    return re.sub(r"\s+", "", text.casefold()).strip("，。?？")


# Only remove phrases which have no bearing on the scope of a question.
def phrasing(text: str) -> str:
    text = canonical(text)
    text = re.sub(
        r"^(?:请问|请|帮我|给我|我想知道|麻烦|查一下|查看|查下|查询指标|查询|看看|看一下|看下|拉一下|统计一下|当前|现在|官方|所有|一下)+",
        "",
        text,
    )
    text = re.sub(
        r"(?:是多少|多少钱|有多少|多少|是什么|有哪些|呢|吗|如何|分别|的|为|是)+$", "", text
    )
    return text


def parse(text: str, given: Row | None = None) -> tuple[str, Row]:
    params = dict(given or {})

    def record(k: str, v: Any) -> str:
        if k in params and str(params[k]) != str(v):
            raise ValueError(f"存在多个 {k} 条件，请明确范围")
        params[k] = v
        return ""

    # Remove a scope marker only together with an actual, bindable lot.
    text = re.sub(
        r"(?:仅限|只看|仅看|限于|仅|只)?\s*(?:批次[：:= ]*([a-zA-Z0-9_-]+)|(?<![a-zA-Z0-9_-])([a-zA-Z0-9_-]+)\s*批(?:次)?)(?:的)?",
        lambda m: record("lot", m[1] or m[2]),
        text,
    )
    text = re.sub(
        r"(\d{4}-\d\d-\d\d)\s*(?:到|至|~)\s*(\d{4}-\d\d-\d\d)",
        lambda m: record("period", m[1] + "/" + m[2]),
        text,
    )
    text = re.sub(
        r"(\d{4})[-年](0?[1-9]|1[012])月?(?![\d-])",
        lambda m: record("month", f"{m[1]}-{int(m[2]):02}"),
        text,
    )
    text = re.sub(
        r"(?:(?:区域|大区)[：:= ]*)?(华东|华北|华南|华中|东北|西北|西南)(?:大区|区域)?",
        lambda m: record("region", m[1]),
        text,
    )
    text = re.sub(
        r"(?:区域|大区)[：:= ]*([\w-]+?)(?=的|[，,\s]|$)", lambda m: record("region", m[1]), text
    )
    text = re.sub(
        r"(?:客户等级|客户级别)[：:= ]*([A-Za-z0-9_-]+)", lambda m: record("tier", m[1]), text
    )
    text = re.sub(
        r"([a-zA-Z_]\w*)=([^\s，,？?]+)", lambda m: record(m[1], m[2]), text, flags=re.ASCII
    )
    return text.replace("，", "").strip().lstrip("的"), params


def scope_labels(spec: Row | None, scope: Row) -> dict[str, str]:
    """Expose only display names for bound parameters, never the full parameter spec."""
    labels = {}
    for key in scope:
        rule = (spec or {}).get(key)
        label = rule.get("label") if isinstance(rule, dict) else None
        if isinstance(label, str) and label.strip():
            labels[key] = label.strip()
    return labels


def dimensions(spec: Row, params: Row) -> dict[str, tuple[Row, Any]]:
    result = {}
    for key, info in spec.items():
        if not isinstance(info, dict):
            raise ValueError("参数定义不完整")
        if info.get("required") and key not in params:
            raise ValueError(f"需要指定{info.get('label', key)}")
    for k, v in params.items():
        if k not in spec:
            raise ValueError(f"该口径无法应用条件 {k}，请修改范围或新增方案")
        rule = spec[k]
        if not isinstance(v, (str, int, float)) or isinstance(v, bool) or not str(v).strip():
            raise ValueError(f"请核对 {k} 的值")
        if rule.get("values") and v not in rule["values"]:
            raise ValueError(f"{k} 不在可用范围内")
        kind = rule.get("type", "text")
        if kind == "integer":
            v = int(str(v))
        elif kind == "range":
            left, right = str(v).split("/")
            start = date.fromisoformat(left)
            end = date.fromisoformat(right) + timedelta(days=1)
            if start >= end:
                raise ValueError("日期范围不正确")
            v = {"gte": str(start), "lt": str(end)}
        elif kind == "month":
            start = date.fromisoformat(str(v) + "-01")
            end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
            v = {"gte": str(start), "lt": str(end)}
        elif kind == "date":
            v = date.fromisoformat(str(v)).isoformat()
        elif kind != "text":
            raise ValueError("不支持的条件类型")
        result[k] = (rule, v)
    return result


def metric_match(
    metrics: list[Any], question: str, params: Row | None
) -> tuple[Any, str, Row] | Row | None:
    q = canonical(question)
    names = [(m, canonical(n)) for m in metrics for n in [m.name, *(m.synonyms or [])] if n]
    exact = [m for m, n in names if n == q]
    partial = [(m, n) for m, n in names if n in q]
    if not partial:
        return None
    try:
        text, args = (question, dict(params or {})) if exact else parse(question, params)
        matches = exact or [m for m, n in partial if phrasing(text) == phrasing(n)]
        unique = {m.name: m for m in matches}
        if len(unique) != 1:
            return clarify(
                "请确认指标及查询范围，未执行全量计算", sorted({m.name for m, n in partial})
            )
        m = next(iter(unique.values()))
        sql = m.sql_expression
        if not args:
            dimensions(getattr(m, "parameters", {}) or {}, args)
            return m, sql, args
        tree = sqlglot.parse_one(sql, read="duckdb")
        if (
            not isinstance(tree, exp.Select)
            or len(list(tree.find_all(exp.Select))) != 1
            or tree.args.get("with_")
        ):
            raise ValueError("该指标需要专用的筛选方案")
        spec = dict(getattr(m, "parameters", {}) or {})
        base = tree.args.get("from_")
        for rule, val in dimensions(spec, args).values():
            field = rule["field"]
            if not IDENT.fullmatch(field) or not base or not isinstance(base.this, exp.Table):
                raise ValueError("筛选字段不适用")
            column = exp.column(field, table=base.this.alias_or_name)
            if isinstance(val, dict):
                tree = tree.where(
                    exp.and_(column >= exp.convert(val["gte"]), column < exp.convert(val["lt"]))
                )
            else:
                tree = tree.where(column.eq(exp.convert(val)))
        return m, tree.sql(dialect="duckdb"), args
    except (ValueError, TypeError, KeyError, SqlglotError) as exc:
        return clarify("请核对指标范围。" + str(exc))


def outcome_intent(text: str) -> tuple[str, str]:
    """Project execution facts over a matched recipe, never issue a new action token."""
    quantity = r"(?:(?:还)?(?:有|剩)(?:下)?多少(?:钱|元|票|单)?)?"
    # A status can precede or follow the action, or qualify a monetary amount.
    # Replace just the display request. The complete business scope must still match.
    if re.search(r"赔|金额|多少钱|多少元", text):
        payout = r"(?:应?赔(?:付|偿|款)?(?:金额)?)"
        for state, bucket in (
            (r"待核实|待核对|待对账", "uncertain"),
            (r"尚未发送|未发送|还没发送", "outstanding"),
        ):
            phrase = rf"{quantity}(?:{payout})?(?:{state})(?:的?{payout})?"
            routed, count = re.subn(phrase, "应赔", text, count=1)
            if count:
                return routed, bucket
    for phrase, bucket in (
        (r"(?:已经|已)赔(?:付|偿)?(?:了)?", "completed"),
        (
            quantity + r"(?:还需(?:要)?|尚需|待|尚未|还要|还没(?:有)?|没(?:有)?|未)赔(?:付|偿)?",
            "outstanding",
        ),
    ):
        if re.search(phrase, text):
            return re.sub(phrase, "应赔", text, count=1), bucket
    return text, ""


def plan_match(rec: Any, question: str, params: Row | None) -> tuple[int, Row]:
    patterns = [rec.name, *rec.question_patterns]
    if canonical(question) in {canonical(x) for x in patterns}:
        return 3, dict(params or {})
    stripped, args = parse(question, params)
    q = phrasing(stripped).lstrip("的")
    if q and q in {phrasing(x) for x in patterns}:
        return 2, args

    # Compare complete intent tokens, never route on a shared substring alone.
    def tokens(t: str, listing: str) -> str:
        t = phrasing(t)
        t = re.sub(r"^(?:这次|本次|此次)", "", t)
        t = re.sub(r"(?:应该|需要|应当|要|应)?赔(?:偿|付|款)?", "赔", t)
        # Only remove explicit display requests. Keep negations, unbound filters and numerals.
        t = re.sub(r"[？?，,。、；;！!]", "", t)
        return re.sub(
            rf"(?:{listing}明细|名单|逐票|分别|每票|合计|总共|总金额|总额|金额|多少钱|多少|为什么|依据是什么|原因|的)+$",
            "",
            t,
        )

    for pattern in patterns:
        # Only omit an object list explicitly requested by this pattern.
        noun = re.search(r"哪些([一-龥a-zA-Z_]{1,32})$", phrasing(pattern))
        listing = ""
        if noun:
            item = re.escape(noun[1])
            listing = rf"哪些{item}|{item}(?:名单|明细)|"
        key = tokens(q, listing)
        if key and key == tokens(pattern, listing):
            return 1, args
    return 0, {}


def match_recipes(
    recipes: list[Any], question: str, params: Row | None
) -> tuple[list[tuple[int, Row, Any]], str]:
    """Explicit workspace definitions take precedence over action outcome paraphrases."""
    options = [(*plan_match(r, question, params), r) for r in recipes]
    if any(score for score, _, _ in options):
        return options, ""
    eligible = [r for r in recipes if any("赔" in p for p in r.question_patterns)]
    if not eligible:
        return options, ""
    routed, bucket = outcome_intent(question)
    if bucket:
        matches = [(*plan_match(r, routed, params), r) for r in eligible]
        if any(score for score, _, _ in matches):
            return matches, bucket
        # Keep incomplete scoped decisions closed, but let unrelated metrics resolve.
        for recipe in eligible:
            for pattern in recipe.question_patterns:
                if "赔" not in pattern:
                    continue
                subject = re.split(r"(?:应该|需要|应当|要|应)?赔", phrasing(pattern), maxsplit=1)[0]
                if subject and subject in phrasing(routed):
                    return matches, bucket
    return options, ""


async def domain_id(session: Any, ns: Any, domain: str | None) -> Any:
    if not domain:
        return None
    return await session.scalar(
        select(Ontology.id).where(
            Ontology.namespace_id == ns, Ontology.slug == domain, Ontology.status == "published"
        )
    )
