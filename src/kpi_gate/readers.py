import csv
import hashlib
import warnings
import zipfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .normalize import blank, header, sensitive


class Usage(ValueError):
    pass


def fingerprint(path):
    with Path(path).open("rb") as f:
        return dict(
            path=str(path),
            sha256=hashlib.file_digest(f, "sha256").hexdigest(),
            size_bytes=f.tell(),
        )


def finding(code, location, expected, observed, hint, severity="error"):
    return dict(
        code=code,
        location=location,
        expected=expected,
        observed=observed,
        remediation=hint,
        severity=severity,
    )


def csv_rows(f):
    first = next((line for line in f if line.strip()), "")
    f.seek(0)
    delim = max(",;", key=lambda d: len(next(csv.reader([first], delimiter=d), [])))
    reader = csv.reader(f, delimiter=delim, strict=True)
    for row in reader:
        yield reader.line_num, row


def start(rows):
    return next(((i, r) for i, r in rows if any(not blank(x) for x in r)), None)


class Table:
    def __init__(self, meta, first, rows, findings):
        self.meta = meta
        self.label = meta["path"] + (f" [{meta['sheet']}]" if meta["sheet"] else "")
        self.rows = rows
        self.manual_sensitive = set()
        self.names = ["" if blank(v) else str(v) for v in first[1]]
        self.keys = list(map(header, self.names))
        self.index = {k: i for i, k in enumerate(self.keys) if k and self.keys.count(k) == 1}
        meta["header_row"] = first[0]
        meta["columns"] = [
            dict(name=n, normalized=k) for n, k in zip(self.names, self.keys, strict=True)
        ]
        for i, (n, k) in enumerate(zip(self.names, self.keys, strict=True), 1):
            loc = f"{self.label} column {i} ({n})"
            if k not in self.index:
                findings.append(
                    finding(
                        "duplicate_header" if k else "blank_header",
                        loc,
                        "unique named column",
                        k or "blank",
                        "Assign a distinct header before mapping columns.",
                        "warning",
                    )
                )
            if sensitive(n):
                findings.append(
                    finding(
                        "sensitive_column",
                        loc,
                        "restricted output",
                        "name matches privacy rule",
                        "Review access before sharing.",
                        "warning",
                    )
                )

    def positions(self, names):
        for n in names:
            if header(n) not in self.index:
                raise Usage(f"{self.label}: supply a unique existing column for {n!r}")
        return [self.index[header(n)] for n in names]

    def __iter__(self):
        width = len(self.names)
        for i, row in self.rows:
            if not row or all(blank(v) for v in row):
                continue
            if len(row) > width and any(not blank(x) for x in row[width:]):
                raise Usage(
                    f"{self.label} row {i}: align extra fields with the header or quote delimiters"
                )
            yield i, tuple(row[:width]) + (None,) * max(0, width - len(row))


@contextmanager
def read(path, sheet, findings):
    with ExitStack() as stack:
        stack.enter_context(warnings.catch_warnings())
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl.*")
        try:
            meta = fingerprint(path)
            meta["sheet"] = None
            ext = Path(path).suffix.lower()
            if ext == ".csv":
                f = stack.enter_context(open(path, encoding="utf-8-sig", newline=""))
                rows = csv_rows(f)
                first = start(rows)
            elif ext == ".xlsx":
                from openpyxl import load_workbook

                book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
                stack.callback(book.close)
                if sheet and sheet not in book.sheetnames:
                    raise Usage(f"{path}: choose an existing sheet instead of {sheet!r}")
                first = None
                sheets = (
                    [book[sheet]]
                    if sheet
                    else [
                        *[ws for ws in book.worksheets if ws.sheet_state == "visible"],
                        *[ws for ws in book.worksheets if ws.sheet_state != "visible"],
                    ]
                )
                for ws in sheets:
                    rows = enumerate(ws.values, 1)
                    first = start(rows)
                    if first:
                        meta["sheet"] = ws.title
                        if ws.sheet_state != "visible":
                            findings.append(
                                finding(
                                    "hidden_sheet",
                                    f"{path} [{ws.title}]",
                                    "visible sheet",
                                    ws.sheet_state,
                                    "Unhide the sheet or select a visible sheet explicitly.",
                                    "warning",
                                )
                            )
                        break
                if first:
                    try:
                        with zipfile.ZipFile(path) as archive:
                            xml = b"".join(
                                archive.read(name)
                                for name in archive.namelist()
                                if name.startswith("xl/worksheets/sheet")
                            )
                        if b"<f>" in xml or b"<f " in xml:
                            findings.append(
                                finding(
                                    "formula_cells",
                                    f"{path} [{meta['sheet']}]",
                                    "cached values reviewed",
                                    "formula cells present",
                                    "Verify cached formula results are current before publishing.",
                                    "warning",
                                )
                            )
                        if b"<mergeCell" in xml:
                            findings.append(
                                finding(
                                    "merged_cells",
                                    f"{path} [{meta['sheet']}]",
                                    "unmerged header and data cells",
                                    "merged cells present",
                                    "Review merged cells; only the top-left value is read.",
                                    "warning",
                                )
                            )
                    except (OSError, zipfile.BadZipFile):
                        pass
            else:
                raise Usage(f"{path}: choose a .csv or .xlsx file")
            if not first:
                raise Usage(
                    f"{path} [{sheet or 'auto'}]: provide a non-empty table with headers"
                )
            table = Table(meta, first, rows, findings)
        except Usage:
            raise
        except Exception:
            raise Usage(
                f"{path} [{sheet or 'auto'}]: verify access and re-export as UTF-8 CSV or valid XLSX"
            ) from None
        yield table
        if fingerprint(path) != {k: meta[k] for k in ("path", "sha256", "size_bytes")}:
            raise Usage(f"{path}: file changed during reading, retry on a static copy")
