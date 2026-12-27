from difflib import SequenceMatcher

from .normalize import NUMERIC, header, identity
from .profile import profile
from .readers import finding, read


def duplicates(table, key):
    with read(table.meta["path"], table.meta["sheet"], []) as again:
        pos = again.positions(key)
        seen = set()
        count = 0
        for _, row in again:
            k = tuple(identity(row[i]) for i in pos)
            count += k in seen
            seen.add(k)
        return count


def diff(old, new, key, findings):
    old_values, new_values = {}, {}
    a, b = profile(old, old_values), profile(new, new_values)
    before = {k: a["columns"][i] for k, i in old.index.items()}
    after = {k: b["columns"][i] for k, i in new.index.items()}
    removed = [k for k in before if k not in after]
    added = [k for k in after if k not in before]
    probable = []
    candidates = []
    for i in removed:
        for j in added:
            x, y = before[i], after[j]
            if x["type"] != y["type"] and not {x["type"], y["type"]} <= NUMERIC:
                continue
            ratio = SequenceMatcher(None, i, j).ratio()
            same = (
                "sum" in x
                and all(
                    x.get(k) == y.get(k)
                    for k in ("min", "max", "sum", "distinct_count", "missing_count")
                )
                and x["distinct_count"] >= 2
            )
            same_values = i in old_values and old_values[i] == new_values.get(j)
            if ratio >= 0.56 or same or same_values:
                candidates.append((ratio + same + same_values, i, j, same, same_values, ratio))
    used = set()
    for _, i, j, same, same_values, ratio in sorted(candidates, reverse=True):
        if i in used or j in used:
            continue
        used.update((i, j))
        probable.append(
            dict(
                old=before[i]["name"],
                new=after[j]["name"],
                confidence="probable",
                name_similarity=round(ratio, 3),
                matching_distinct_values=same_values,
                matching_numeric_profile=same,
            )
        )
    changes = []
    for k, x in before.items():
        if k not in after:
            continue
        y = after[k]
        fields = ["missing_percentage"] + (["sum", "mean"] if "sum" in x and "sum" in y else [])
        change = dict(
            old_name=x["name"],
            new_name=y["name"],
            old_type=x["type"],
            new_type=y["type"],
            type_changed=x["type"] != y["type"],
        )
        for f in fields:
            change[f] = dict(
                old=x[f],
                new=y[f],
                delta=round(y[f] - x[f], 6) if f == "missing_percentage" else y[f] - x[f],
            )
        changes.append(change)
    result = dict(
        added=[after[k]["name"] for k in added],
        removed=[before[k]["name"] for k in removed],
        probable_renames=probable,
        columns=changes,
        row_count=dict(
            old=a["row_count"], new=b["row_count"], delta=b["row_count"] - a["row_count"]
        ),
        duplicate_keys=None,
    )
    inferred = key is None
    if inferred:
        key = next(
            (
                names
                for names in a["candidate_keys"] + b["candidate_keys"]
                if all(header(n) in before and header(n) in after for n in names)
            ),
            None,
        )
    if key:
        lhs, rhs = duplicates(old, key), duplicates(new, key)
        result["duplicate_keys"] = dict(
            key=key, inferred=inferred, old=lhs, new=rhs, delta=rhs - lhs
        )
    for code, n in [
        ("added_columns", len(added)),
        ("removed_columns", len(removed)),
        ("type_changes", sum(x["type_changed"] for x in changes)),
        ("duplicate_key_change", int(bool(key and lhs != rhs))),
    ]:
        if n:
            findings.append(
                finding(
                    code,
                    new.label,
                    "stable schema and keys",
                    dict(changes=n),
                    "Review drift before adopting this file.",
                    "warning",
                )
            )
    return result
