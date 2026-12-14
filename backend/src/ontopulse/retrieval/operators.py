"""Read-only transformations. Reject ambiguous joins and incomplete periods."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from .plans import Row, number, scalar


def result(v: Decimal) -> str | int:
    return int(v) if v == v.to_integral_value() else format(v, "f")


def transform(s: Row, outputs: dict[str, Any]) -> list[Row]:
    kind = s["kind"]
    rows = outputs[s["input"]]
    if kind == "left_join":
        index = {}
        cols = s["columns"]
        if not isinstance(cols, dict) or not cols:
            raise ValueError("请指定输出列与右侧字段")
        for r in outputs[s["right"]]:
            key = scalar(r[s["right_key"]])
            if key in index:
                raise ValueError("右侧关联键重复，请先聚合")
            index[key] = {k: r[v] for k, v in cols.items()}
        if len({type(k) for k in index} | {type(scalar(r[s["key"]])) for r in rows}) > 1:
            raise ValueError("关联键类型不一致")
        if any(r.keys() & cols.keys() for r in rows):
            raise ValueError("投影字段重名")
        return [{**r, **index.get(r[s["key"]], dict.fromkeys(cols))} for r in rows]
    if kind == "group_by":
        keys = s["keys"]
        sums = s.get("sums", [])
        month = s.get("month")
        if (
            not isinstance(keys, list)
            or (month and month not in keys)
            or len(set([*keys, *sums, "count"])) != len(keys) + len(sums) + 1
        ):
            raise ValueError("请核对分组字段")
        groups: dict[tuple[Any, ...], Row] = {}
        for r in rows:
            key_tuple = tuple(
                datetime.fromisoformat(str(r[k])).strftime("%Y-%m") if k == month else scalar(r[k])
                for k in keys
            )
            group = groups.setdefault(key_tuple, dict(zip(keys, key_tuple, strict=True)))
            group["count"] = group.get("count", 0) + 1
            for field in sums:
                group[field] = group.get(field, Decimal(0)) + number(r[field])
        return [{**g, **{f: result(g[f]) for f in sums}} for g in groups.values()]
    label = s.get("as", kind)
    if any(label in row for row in rows):
        raise ValueError("结果字段重名")
    if kind == "ratio":
        return [
            {
                **r,
                label: result(number(r[s["numerator"]]) / d)
                if (d := number(r[s["denominator"]]))
                else None,
            }
            for r in rows
        ]
    months = s.get("months", 1)
    if months not in (1, 12):
        raise ValueError("请选择环比或同比")

    def period(row: Row, lag: int = 0) -> tuple[Any, ...]:
        dt = datetime.strptime(str(row[s["month"]]), "%Y-%m")
        return (*(scalar(row[k]) for k in s.get("keys", [])), dt.year * 12 + dt.month - lag)

    lookup = {period(r): number(r[s["field"]]) for r in rows}
    if len(lookup) != len(rows):
        raise ValueError("同一期间存在多条记录")
    return [
        {
            **r,
            label: result((lookup[period(r)] - prev) / prev)
            if (prev := lookup.get(period(r, months)))
            else None,
        }
        for r in rows
    ]


def watermark(step: Row, rows: list[Row], start: datetime) -> Row:
    field = step.get("as_of")
    stamp = None
    if field:
        if not rows:
            raise ValueError("无法验证数据时间")
        times = [datetime.fromisoformat(str(row[field])) for row in rows]
        if any(t.tzinfo is None for t in times):
            raise ValueError("水位需要时区")
        stamp = max(times).astimezone(UTC)
    if "max_age_seconds" in step and (
        not stamp or not 0 <= (datetime.now(UTC) - stamp).total_seconds() <= step["max_age_seconds"]
    ):
        raise ValueError("数据已过期或时间不可用")
    return {
        "source": step["class_name"],
        "read_at": start.isoformat(),
        "as_of": stamp.isoformat() if stamp else None,
    }
