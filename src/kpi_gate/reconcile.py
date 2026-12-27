from collections import Counter, defaultdict
from decimal import Decimal

from .normalize import NUMERIC, blank, header, identity, parse, sensitive, sensitive_value
from .readers import Usage, finding

STATUSES = ("exact", "within_tolerance", "mismatch", "missing_left", "missing_right", "invalid")


class Aggregate:
    def __init__(self):
        self.total = Decimal(0)
        self.n = 0
        self.invalid = False

    def add(self, value):
        if value is None:
            self.invalid = True
        else:
            self.n += 1
            self.total += value

    def value(self, agg):
        if self.invalid or (agg == "mean" and not self.n):
            return None
        return self.total / self.n if agg == "mean" else self.total


def group(table, keys, metric, agg, findings):
    indexes = table.positions(keys)
    (i,) = table.positions([metric])
    groups = defaultdict(Aggregate)
    total = Aggregate()
    errors = Counter()
    key_shape = [False] * len(indexes)
    metric_shape = False
    for _, row in table:
        key = tuple(identity(row[j]) for j in indexes)
        for n, j in enumerate(indexes):
            key_shape[n] = key_shape[n] or bool(sensitive_value(row[j]))
        if None in key:
            errors["missing_key"] += 1
        v = row[i]
        metric_shape = metric_shape or bool(sensitive_value(v))
        value = None
        if not blank(v):
            if agg == "count":
                value = 1
            else:
                t, p = parse(v)
                if t in NUMERIC:
                    value = p
        if value is None:
            errors["invalid_metric"] += 1
        groups[key].add(value)
        total.add(value)
    if not groups and agg == "mean":
        errors["invalid_metric"] += 1
    for code, n in errors.items():
        col = metric if code == "invalid_metric" else ", ".join(keys)
        findings.append(
            finding(
                code,
                f"{table.label} / {col}",
                "complete valid values",
                dict(occurrences=n),
                "Correct missing or invalid cells before comparing.",
            )
        )
    return (
        {k: v.value(agg) for k, v in groups.items()},
        total.value(agg),
        key_shape,
        metric_shape,
    )


def reconcile(left, right, keys, metric, aggregation, tolerance, relative_tolerance, findings):
    if sensitive(metric) or header(metric) in left.manual_sensitive | right.manual_sensitive:
        raise Usage(
            f"{left.label}, {right.label}: choose a non-sensitive metric instead of {metric!r}"
        )
    a, x, a_key_shape, a_metric_shape = group(left, keys, metric, aggregation, findings)
    b, y, b_key_shape, b_metric_shape = group(right, keys, metric, aggregation, findings)
    if a_metric_shape or b_metric_shape:
        raise Usage(
            f"{left.label}, {right.label}: choose a non-sensitive metric instead of {metric!r}"
        )

    def compare(lhs, rhs):
        if lhs is None or rhs is None:
            return dict(left=lhs, right=rhs, difference=None, status="invalid")
        delta = rhs - lhs
        limit = max(tolerance, relative_tolerance * max(abs(lhs), abs(rhs)))
        status = (
            "exact" if not delta else "within_tolerance" if abs(delta) <= limit else "mismatch"
        )
        return dict(left=lhs, right=rhs, difference=delta, status=status)

    rows = []
    counts = dict.fromkeys(STATUSES, 0)
    private = [
        sensitive(k)
        or header(k) in left.manual_sensitive | right.manual_sensitive
        or a_key_shape[i]
        or b_key_shape[i]
        for i, k in enumerate(keys)
    ]
    for key in dict.fromkeys([*a, *b]):
        row = compare(a.get(key), b.get(key))
        if key not in a:
            row["status"] = "missing_left"
        elif key not in b:
            row["status"] = "missing_right"
        counts[row["status"]] += 1
        row["key"] = {
            name: "[redacted]" if hide else v
            for name, hide, v in zip(keys, private, key, strict=True)
        }
        rows.append(row)
    rows.sort(
        key=lambda rhs: (
            abs(rhs["difference"]) if rhs["difference"] is not None else Decimal(-1)
        ),
        reverse=True,
    )
    grand = compare(x, y)
    for status, n in counts.items():
        if n and status not in ("exact", "within_tolerance"):
            findings.append(
                finding(
                    status,
                    f"{metric} by {', '.join(keys)}",
                    "both sides within tolerance",
                    dict(groups=n),
                    "Compare source rows for these groups.",
                )
            )
    if grand["status"] == "mismatch":
        findings.append(
            finding(
                "total_mismatch",
                metric,
                "totals within tolerance",
                grand["difference"],
                "Review source totals and aggregation.",
            )
        )
    summary = dict(
        keys=keys,
        metric=metric,
        aggregation=aggregation,
        tolerance=tolerance,
        relative_tolerance=relative_tolerance,
        left_total=x,
        right_total=y,
        difference=grand["difference"],
        total_status=grand["status"],
        status_counts=counts,
    )
    return dict(total=grand, groups=rows), summary
