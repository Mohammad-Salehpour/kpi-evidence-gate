import hashlib
from datetime import datetime, time
from decimal import Decimal
from itertools import combinations

from .normalize import NUMERIC, TEMPORAL, blank, identity, parse, sensitive, sensitive_value


class Stats:
    def __init__(self):
        self.types = set()
        self.missing = 0
        self.values = set()
        self.total = Decimal(0)
        self.low = self.high = None
        self.sensitive_hits = 0
        self.sensitive_reason = None

    def add(self, v):
        if blank(v):
            self.missing += 1
            return
        reason = sensitive_value(v)
        if reason:
            self.sensitive_hits += 1
            self.sensitive_reason = self.sensitive_reason or reason
        t, p = parse(v)
        self.types.add(t)
        self.values.add((t, p))
        if t in NUMERIC:
            self.total += p
        elif t == "date":
            p = datetime.combine(p, time())
        elif t != "datetime":
            return
        if self.low is None or type(self.low) is not type(p):
            self.low = self.high = p
        else:
            if p < self.low:
                self.low = p
            if p > self.high:
                self.high = p

    def result(self, name, key, n, manual=False):
        types = self.types or {"string"}
        t = (
            next(iter(types))
            if len(types) == 1
            else "decimal"
            if types <= NUMERIC
            else "datetime"
            if types <= TEMPORAL
            else "string"
        )
        out = dict(
            name=name,
            normalized=key,
            type=t,
            observed_types=sorted(self.types),
            missing_count=self.missing,
            missing_percentage=round(100 * self.missing / (n or 1), 6),
            distinct_count=len(self.values),
            sensitive=sensitive(name) or manual or self.sensitive_hits > 0,
            sensitive_reason=(
                "declared sensitive"
                if manual
                else "name matches privacy rule"
                if sensitive(name)
                else self.sensitive_reason
            ),
        )
        if not out["sensitive"]:
            if t in NUMERIC:
                out.update(
                    min=self.low,
                    max=self.high,
                    sum=self.total,
                    mean=self.total / (n - self.missing),
                )
            if t in TEMPORAL:
                lo, hi = self.low, self.high
                if t == "date":
                    lo, hi = lo.date(), hi.date()
                out.update(min=lo.isoformat(), max=hi.isoformat())
        return out


def profile(table, signatures=None):
    stats = [Stats() for _ in table.names]
    seen = set()
    pairs = {}
    sample = []
    n = 0
    for n, (_, row) in enumerate(table, 1):
        seen.add(hashlib.blake2b(repr(row).encode(), digest_size=16).digest())
        for stat, v in zip(stats, row, strict=True):
            stat.add(v)
        if n <= 64:
            sample.append(row)
            if n == 64:
                pairs = pair_candidates(sample, table)
        else:
            for pair in list(pairs):
                key = tuple(identity(row[i]) for i in pair)
                if None in key or key in pairs[pair]:
                    del pairs[pair]
                else:
                    pairs[pair].add(key)
    cols = [
        s.result(table.names[i], table.keys[i], n, table.keys[i] in table.manual_sensitive)
        for i, s in enumerate(stats)
    ]
    if signatures is not None:
        for k, i in table.index.items():
            if not cols[i]["sensitive"] and len(stats[i].values) >= 2:
                # Internal only. Compare distinct values regardless of row order.
                digest = hashlib.sha256()
                for item in sorted(map(repr, stats[i].values)):
                    digest.update(item.encode() + b"\0")
                signatures[k] = digest.digest()
    singles = [
        i
        for i in table.index.values()
        if n >= 2 and cols[i]["distinct_count"] == n and not cols[i]["sensitive"]
    ]
    if 2 <= n < 64:
        pairs = pair_candidates(sample, table)
    keys = [[table.names[i]] for i in singles] + [
        [table.names[i] for i in pair] for pair in pairs if not set(pair).intersection(singles)
    ]
    return dict(
        row_count=n,
        column_count=len(cols),
        duplicate_row_count=n - len(seen),
        columns=cols,
        candidate_keys=keys,
    )


def pair_candidates(rows, table):
    pairs = {}
    for pair in combinations(
        [i for i in table.index.values() if table.keys[i] not in table.manual_sensitive][:20], 2
    ):
        keys = {tuple(identity(r[i]) for i in pair) for r in rows}
        if (
            len(keys) == len(rows)
            and all(None not in k for k in keys)
            and all(len({k[i] for k in keys}) < len(rows) for i in range(2))
        ):
            pairs[pair] = keys
            if len(pairs) == 3:
                break
    return pairs
