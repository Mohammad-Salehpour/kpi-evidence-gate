import argparse
import sys
from contextlib import ExitStack
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

import yaml

from . import __version__, contract, report
from .drift import diff
from .normalize import TEMPORAL, header, parse, parse_text
from .profile import profile
from .readers import Usage, read
from .reconcile import reconcile

POLICY = "v1 · Headers ignore whitespace, ZWNJ and case and fold Arabic yeh/kaf. Keys translate digits and canonicalize dates. Jalali years 1200–1599 convert to Gregorian. Grouped commas, decimal points, decimal commas, Arabic separators, percentages and parentheses are parsed. Empty rows skipped. XLSX uses cached values."


def tolerance(s):
    try:
        x = Decimal(s)
        if x.is_finite() and x >= 0:
            return x
    except InvalidOperation:
        pass
    raise argparse.ArgumentTypeError("use a finite nonnegative tolerance")


def keys(s):
    names = [x.strip() for x in s.split(",")]
    if not all(map(header, names)) or len(set(map(header, names))) != len(names):
        raise argparse.ArgumentTypeError("supply distinct comma-separated column names")
    return names


def parser():
    p = argparse.ArgumentParser(
        prog="kpi-gate", description="Validate local Excel and CSV evidence."
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    for name, args in [
        ("profile", ["INPUT"]),
        ("contract", ["INPUT"]),
        ("check", ["INPUT"]),
        ("diff", ["OLD", "NEW"]),
        ("reconcile", ["LEFT", "RIGHT"]),
    ]:
        q = sub.add_parser(name)
        if name == "contract":
            q = q.add_subparsers(required=True).add_parser("init")
            q.add_argument("--out", required=True)
        else:
            q.add_argument("--json")
            q.add_argument("--html")
        q.add_argument(
            "inputs",
            nargs=len(args),
            metavar="INPUT" if len(args) == 1 else "FILE",
            help=" then ".join(args),
        )
        q.add_argument("--sheet")
        q.add_argument("--sensitive-column", action="append", default=[])
        if name == "check":
            q.add_argument("--contract", required=True)
            q.add_argument("--as-of")
        if name in ("diff", "reconcile"):
            q.add_argument("--key", type=keys, required=name == "reconcile")
        if name == "reconcile":
            q.add_argument("--metric", required=True)
            q.add_argument("--aggregation", choices=["sum", "mean", "count"], default="sum")
            for opt in ("--tolerance", "--relative-tolerance"):
                q.add_argument(opt, type=tolerance, default=Decimal(0))
    return p


def run(a):
    cmd = a.command
    sources = [*a.inputs] + ([a.contract] if cmd == "check" else [])
    outputs = [a.out] if cmd == "contract" else [x for x in (a.json, a.html) if x]
    paths = list(map(Path, sources))
    for out in map(Path, outputs):
        if any(
            out.resolve() == p.resolve() or (out.exists() and p.exists() and out.samefile(p))
            for p in paths
        ):
            raise Usage(f"{out}: choose separate output paths to preserve evidence")
        paths.append(out)
    findings = []
    now = datetime.now(timezone.utc)
    evidence = dict(
        tool="kpi-gate",
        tool_version=__version__,
        command=cmd,
        generated_at=now.isoformat(),
        contract=None,
        findings=findings,
        normalization=POLICY,
    )
    with ExitStack() as stack:
        tables = [stack.enter_context(read(x, a.sheet, findings)) for x in a.inputs]
        for table in tables:
            table.manual_sensitive = {header(x) for x in a.sensitive_column}
        evidence["inputs"] = [t.meta for t in tables]
        t = tables[0]
        if cmd in ("profile", "contract"):
            result = profile(t)
            if cmd == "contract":
                result = contract.draft(t, result)
        elif cmd == "check":
            spec, evidence["contract"] = contract.load(a.contract)
            as_of = now.date()
            if a.as_of:
                typ, parsed = parse(a.as_of)
                if typ not in TEMPORAL:
                    raise Usage("--as-of: supply a Jalali or Gregorian date")
                as_of = parsed.date() if hasattr(parsed, "date") else parsed
            result = contract.check(t, spec, findings, as_of)
        elif cmd == "diff":
            result = diff(*tables, a.key, findings)
        else:
            result, evidence["reconciliation"] = reconcile(
                *tables,
                a.key,
                a.metric,
                a.aggregation,
                a.tolerance,
                a.relative_tolerance,
                findings,
            )
    if cmd == "contract":
        Path(a.out).write_text(
            yaml.safe_dump(result, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        print(f"Wrote {a.out}. Review inferred types and keys before publishing.")
        return 0
    failed = any(x["severity"] == "error" for x in findings)
    status = "fail" if failed else "warning" if findings else "pass"
    evidence["status"] = status
    doc = {"evidence": evidence, cmd: result}
    if a.json:
        Path(a.json).write_text(report.encoded(doc), encoding="utf-8")
    if a.html:
        Path(a.html).write_text(report.html(doc), encoding="utf-8")
    if cmd == "reconcile":
        s = evidence["reconciliation"]
        summary = f"{a.metric} {s['left_total']} vs {s['right_total']} ({s['total_status']}) · {s['status_counts']}"
    elif cmd == "diff":
        summary = f"rows {result['row_count']['old']} -> {result['row_count']['new']}, added {len(result['added'])}, removed {len(result['removed'])}"
    else:
        summary = f"{result['row_count']} rows, {len(t.names)} columns"
    print(f"{cmd} {status.upper()} | {summary} | {len(findings)} findings")
    if not outputs:
        for f in findings[:12]:
            print(f"{f['code']} | {f['location']} | {f['remediation']}")
    return int(failed)


def main(argv=None):
    a = parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and stream.encoding.lower() not in ("utf-8", "utf8"):
            stream.reconfigure(errors="backslashreplace")
    try:
        with localcontext() as ctx:
            ctx.prec = 50
            return run(a)
    except Usage as e:
        print(f"kpi-gate: {e}", file=sys.stderr)
    except OSError as e:
        print(
            f"kpi-gate: {e.filename or a.inputs}: check paths and permissions", file=sys.stderr
        )
    except Exception:
        print(
            f"kpi-gate: {a.inputs} [{a.sheet or 'auto'}]: check file encoding, rows and sheet, then re-export as UTF-8 CSV or XLSX",
            file=sys.stderr,
        )
    finally:
        parse_text.cache_clear()
    return 2


if __name__ == "__main__":
    sys.exit(main())
