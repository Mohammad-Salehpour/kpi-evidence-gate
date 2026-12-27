import hashlib
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import yaml

from .normalize import (
    NUMERIC,
    TEMPORAL,
    blank,
    compatible,
    header,
    identity,
    parse,
    sensitive,
    sensitive_value,
)
from .readers import Usage, finding


class Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("duplicate YAML field")
        return result


def require(ok, rule):
    if not ok:
        raise ValueError(rule)


def named(v):
    return isinstance(v, str) and bool(header(v))


def fields(obj, allowed, where):
    require(
        isinstance(obj, dict) and set(obj) <= set(allowed.split()),
        f"check fields in {where} ({allowed})",
    )


def validate(c):
    fields(c, "version dataset columns keys metrics", "contract")
    require(type(c.get("version")) is int and c["version"] == 1, "use version 1")
    ds = c.get("dataset")
    fields(ds, "name owner freshness", "dataset")
    require(named(ds.get("name")) and named(ds.get("owner")), "provide dataset name and owner")
    require(
        isinstance(c.get("columns"), list) and c["columns"], "provide a nonempty columns list"
    )
    cols = {}
    for i, col in enumerate(c["columns"], 1):
        loc = f"column {i}"
        fields(col, "name type required allowed_values min max sensitive", loc)
        require(
            named(col.get("name")) and header(col["name"]) not in cols,
            f"{loc} needs a unique name",
        )
        loc = col["name"]
        t = col.get("type")
        require(
            t in NUMERIC | TEMPORAL | {"string", "boolean"}
            and type(col.get("required")) is bool,
            f"{loc} needs a supported type and boolean required",
        )
        require(
            "sensitive" not in col or type(col["sensitive"]) is bool,
            f"{loc} sensitive must be boolean",
        )
        cols[header(loc)] = t
        if "allowed_values" in col:
            a = col["allowed_values"]
            require(
                isinstance(a, list)
                and a
                and all(
                    isinstance(v, (str, int, float, date))
                    and not blank(v)
                    and compatible(t, parse(v)[0])
                    for v in a
                ),
                f"{loc} needs a nonempty allowed_values list matching its type",
            )
        bounds = []
        for b in ("min", "max"):
            if b in col:
                typ, p = parse(col[b])
                require(
                    (t in NUMERIC and typ in NUMERIC) or (t in TEMPORAL and typ == t),
                    f"{loc} needs valid numeric or temporal bounds",
                )
                bounds.append(p)
        require(bounds == sorted(bounds), f"{loc} minimum must not exceed maximum")
    for k in ("keys", "metrics"):
        require(isinstance(c.setdefault(k, []), list), f"use a list for {k}")
    for key in c["keys"]:
        require(
            isinstance(key, list)
            and key
            and all(named(n) and header(n) in cols for n in key)
            and len(set(map(header, key))) == len(key),
            "reference distinct declared columns in each key",
        )
    if "freshness" in ds:
        f = ds["freshness"]
        fields(f, "column max_age_days", "freshness")
        require(
            named(f.get("column"))
            and cols.get(header(f["column"])) in TEMPORAL
            and type(f.get("max_age_days")) is int
            and f["max_age_days"] >= 0,
            "use a declared date or datetime column and nonnegative integer max_age_days",
        )
    names = set()
    for m in c["metrics"]:
        fields(m, "name column aggregation definition unit", "metric")
        require(
            all(
                named(m.get(k)) for k in ("name", "column", "aggregation", "definition", "unit")
            )
            and m["name"] not in names,
            "provide unique metric name, column, aggregation, definition and unit",
        )
        names.add(m["name"])
        k = header(m["column"])
        require(
            k in cols
            and (
                m["aggregation"] == "count"
                or (m["aggregation"] in ("sum", "mean") and cols[k] in NUMERIC)
            ),
            f"{m['column']}: declare a numeric column for sum/mean or use count on a declared column",
        )


def load(path):
    try:
        raw = Path(path).read_bytes()
        c = yaml.load(raw, Loader=Loader)
        validate(c)
    except (yaml.YAMLError, OSError, UnicodeError, TypeError, RecursionError, OverflowError):
        raise Usage(f"{path}: verify readable UTF-8 YAML and version 1 field types") from None
    except ValueError as e:
        raise Usage(f"{path}: invalid contract, {e}") from None
    return c, dict(path=str(path), sha256=hashlib.sha256(raw).hexdigest(), version=1)


def draft(table, p):
    if len(table.index) != len(table.names):
        raise Usage(
            f"{table.label}: name blank headers and disambiguate duplicates before contract init"
        )
    cols = [
        dict(
            name=x["name"],
            type="string" if x["sensitive"] else x["type"],
            required=x["missing_count"] == 0,
            **({"sensitive": True} if x["sensitive"] else {}),
        )
        for x in p["columns"]
    ]
    return dict(
        version=1,
        dataset=dict(name=Path(table.meta["path"]).stem, owner="analytics"),
        columns=cols,
        keys=p["candidate_keys"][:1],
        metrics=[],
    )


def typed(t, v):
    if t == "string":
        return str(v)
    val = parse(v)[1]
    return val.date() if t == "date" and isinstance(val, datetime) else val


def check(table, c, findings, today):
    counts = Counter()

    def issue(code, name, expected, hint):
        counts[code, name, expected, hint] += 1

    cols = {header(x["name"]): x for x in c["columns"]}
    rules = []
    for k, col in cols.items():
        name, t = col["name"], col["type"]
        if k not in table.index:
            issue(
                "missing_column",
                name,
                "one unambiguous column",
                "Check the header or update the contract.",
            )
            continue
        allowed = {typed(t, v) for v in col.get("allowed_values", [])}
        lo, hi = (typed(t, col[b]) if b in col else None for b in ("min", "max"))
        rules.append((table.index[k], name, t, col["required"], allowed, lo, hi))
    for name in table.names:
        if header(name) not in cols:
            issue("unexpected_column", name, "declared column", "Review the schema change.")
    keys = [
        (table.positions(key), ", ".join(key), set())
        for key in c["keys"]
        if all(header(n) in table.index for n in key)
    ]
    metrics = {header(m["column"]): [Decimal(0), 0, False] for m in c["metrics"]}
    shape_sensitive = set()
    fresh = c["dataset"].get("freshness")
    fk = header(fresh["column"]) if fresh else None
    latest = None
    n = 0
    for _, row in table:
        n += 1
        for pos, name, seen in keys:
            key = tuple(identity(row[i]) for i in pos)
            if None in key:
                issue("missing_key", name, "complete key", "Supply missing key fields.")
            if key in seen:
                issue(
                    "duplicate_key", name, "unique key", "Resolve duplicate records at source."
                )
            seen.add(key)
        for i, name, t, required, allowed, lo, hi in rules:
            v = row[i]
            k = table.keys[i]
            if blank(v):
                if required:
                    issue("missing_required", name, "nonblank", "Supply required values.")
                if k in metrics:
                    metrics[k][2] = True
                continue
            if t != "string" and not compatible(t, parse(v)[0]):
                issue("type_mismatch", name, t, "Correct the source type or contract.")
                if k in metrics:
                    metrics[k][2] = True
                continue
            if sensitive_value(v):
                shape_sensitive.add(k)
            value = typed(t, v)
            if (lo is not None and value < lo) or (hi is not None and value > hi):
                issue(
                    "out_of_range",
                    name,
                    "within contract bounds",
                    "Review min and max at source.",
                )
            if allowed and value not in allowed:
                issue(
                    "not_allowed",
                    name,
                    "contract allowed_values",
                    "Map to an approved category.",
                )
            if k == fk:
                d = value.date() if isinstance(value, datetime) else value
                latest = max(latest, d) if latest else d
            if k in metrics:
                if t in NUMERIC:
                    metrics[k][0] += value
                metrics[k][1] += 1
    result = dict(row_count=n, metrics=[])
    if fresh:
        age = (today - latest).days if latest else None
        result["freshness"] = dict(as_of=today.isoformat(), **fresh)
        if not (
            sensitive(fresh["column"])
            or fk in table.manual_sensitive
            or cols[fk].get("sensitive")
            or fk in shape_sensitive
        ):
            result["freshness"]["age_days"] = age
        if age is not None and age < 0:
            issue(
                "future_data",
                fresh["column"],
                "latest date not after as-of date",
                "Correct future dates or the as-of date.",
            )
        if age is None or age > fresh["max_age_days"]:
            issue(
                "stale_data",
                fresh["column"],
                f"latest within {fresh['max_age_days']} days",
                "Refresh the source and verify dates.",
            )
    for m in c["metrics"]:
        k = header(m["column"])
        total, count, bad = metrics[k]
        agg = m["aggregation"]
        invalid = bad or not count or k not in table.index
        if invalid:
            issue(
                "invalid_metric", m["column"], m["name"], "Supply complete valid metric values."
            )
        value = (
            None
            if invalid
            or sensitive(k)
            or k in table.manual_sensitive
            or cols[k].get("sensitive")
            or k in shape_sensitive
            else count
            if agg == "count"
            else total
            if agg == "sum"
            else total / count
        )
        result["metrics"].append(
            dict(
                **m,
                total=value,
                redacted=bool(
                    sensitive(k)
                    or k in table.manual_sensitive
                    or cols[k].get("sensitive")
                    or k in shape_sensitive
                ),
                valid=not invalid,
            )
        )
    for (code, name, expected, hint), count in counts.items():
        findings.append(
            finding(code, f"{table.label} / {name}", expected, dict(occurrences=count), hint)
        )
    return result
