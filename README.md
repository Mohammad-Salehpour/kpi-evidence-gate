# KPI Evidence Gate

[خلاصهٔ فارسی](README.fa.md) · [Sample reconciliation](samples/reconcile.html)

Two reports both show **2,250** in sales. One moves **200** from north to south. A total-only check passes. Which report should the BI team publish?

KPI Evidence Gate validates Excel and CSV files against a data contract, detects drift, reconciles grouped KPIs, and records the evidence behind each result.

## Install

Install the CLI from PyPI in a Python 3.11+ environment:

```bash
python -m pip install kpi-gate
```

To work from source, clone the repository and run `python -m pip install -e .` in an activated virtual environment. Once installed, the CLI and tests run offline. See [Contributing](CONTRIBUTING.md) for development dependencies.

## Two-minute demo

Use a shell that continues after a nonzero exit. Run each command from the repository root. Regeneration overwrites the four synthetic examples. Reports and the proposed contract go in the current directory.

```bash
python scripts/generate_examples.py
kpi-gate profile examples/messy_sales.xlsx --json profile.json --html profile.html
kpi-gate contract init examples/source.csv --out draft.yaml
kpi-gate check examples/messy_sales.xlsx --contract examples/contract.yaml --json check.json --html check.html
kpi-gate diff examples/source.csv examples/dashboard.csv --key date,region --json diff.json --html diff.html
kpi-gate reconcile examples/source.csv examples/dashboard.csv --key date,region --metric revenue --tolerance 0.001 --json reconcile.json --html reconcile.html
```

| Step | Exit | What to look for |
|---|---:|---|
| Generate | 0 | The same synthetic inputs are rebuilt. |
| Profile | 0 | The first populated sheet is sales. Row 3 contains headers. The national ID column triggers a warning. |
| Contract init | 0 | Review draft.yaml before adopting any inferred key. |
| Check | 1 | The workbook repeats a date and region, omits a sale and has a negative amount. The incomplete metric has a null total. |
| Diff | 0 | Both CSVs have three rows, the same schema, sum and mean. |
| Reconcile | 1 | Open reconcile.html. North is down 200, south is up 200, and west matches. Both totals are 2,250. |

The workbook illustrates intake problems. The CSV pair is a separate, complete reconciliation case. See the [saved reports](samples/) for both.

## CLI reference

```text
kpi-gate profile INPUT [--sheet NAME] [--sensitive-column NAME] [--json FILE] [--html FILE]
kpi-gate contract init INPUT --out FILE [--sheet NAME]
kpi-gate check INPUT --contract FILE [--sheet NAME] [--as-of DATE] [--sensitive-column NAME] [--json FILE] [--html FILE]
kpi-gate diff OLD NEW [--key A,B] [--sheet NAME] [--json FILE] [--html FILE]
kpi-gate reconcile LEFT RIGHT --key A,B --metric COL [--aggregation sum|mean|count]
    [--tolerance N] [--relative-tolerance N] [--sheet NAME] [--json FILE] [--html FILE]
```

- Inputs can mix UTF-8 CSV (optional BOM, comma or semicolon) and XLSX. The sheet selection applies to every workbook in a command. By default each uses its first nonempty visible worksheet. The first populated row supplies headers.
- Without output flags, read the terminal summary. Code **0** means pass or warnings, **1** means failed validation or reconciliation, and **2** means usage, contract or I/O error. On code 2 use stderr and disregard any previous report at that path.
- Profile reports missing percentages on a 0–100 scale. Diff reports new minus old, including percentage-point changes. Schema changes are advisory. Probable renames stay in added and removed lists for review.
- Reconciliation defaults to sum. Mean uses all underlying rows. Count counts populated metric cells. A blank metric fails the comparison in all modes. Signed differences are right minus left. A nonzero difference passes when its magnitude is at most the larger of the absolute tolerance and the relative fraction times the larger absolute operand. Both tolerances default to zero. Missing groups fail even if their values are zero. Comparable groups sort by absolute difference, then unpaired or invalid groups follow.

## Contract example

A starting contract for examples/source.csv follows. The [workbook contract](examples/contract.yaml) shows Persian header matching. To enforce freshness, add a dataset field such as `freshness: {column: date, max_age_days: 7}`. The historical examples will fail that rule.

```yaml
version: 1
dataset:
  name: sales
  owner: analytics
columns:
  - {name: date, type: date, required: true}
  - name: region
    type: string
    required: true
    allowed_values: [north, south, east, west]
  - {name: revenue, type: decimal, required: true, min: 0}
keys:
  - [date, region]
metrics:
  - name: revenue_total
    column: revenue
    aggregation: sum
    definition: Sum of recognized revenue for the reporting period.
    unit: currency
```

Every declared column must exist. Required controls blank cells. Types are integer, decimal, boolean, date, datetime and string. Numeric and temporal bounds are inclusive. Quote string literals such as 'yes' in YAML. Review generated drafts for business meaning, units and acceptable categories. Add metric definitions and freshness rules explicitly.

### Freshness and `--as-of` examples

Save the contract above as `sales.yaml` with `freshness: {column: date, max_age_days: 7}` under `dataset`. `examples/source.csv` has a latest `date` of `2024-03-21`. Pass `--as-of` with a Gregorian or Jalali date to evaluate freshness reproducibly (without `--as-of`, today's date is used):

```bash
# Current: 2024-03-25 - 2024-03-21 = 4 days (<= 7) -> exit 0
kpi-gate check examples/source.csv --contract sales.yaml --as-of 2024-03-25

# Stale: 2024-04-05 - 2024-03-21 = 15 days (> 7) -> exit 1 (stale_data)
kpi-gate check examples/source.csv --contract sales.yaml --as-of 2024-04-05

# Future-dated: 2024-03-19 - 2024-03-21 = -2 days (< 0) -> exit 1 (future_data)
kpi-gate check examples/source.csv --contract sales.yaml --as-of 2024-03-19
```

| Case | `--as-of` | `age_days` | Finding | Exit |
|---|---|---:|---|---:|
| Current | `2024-03-25` | 4 | *(none)* | 0 |
| Stale | `2024-04-05` | 15 | `stale_data` | 1 |
| Future-dated | `2024-03-19` | -2 | `future_data` | 1 |

If the freshness column is marked sensitive (manually, in the contract, or by value/header detection), `age_days` is omitted from the JSON report.

## Evidence and privacy

Each JSON file has an evidence object and a command-specific result. Evidence records the command, tool version, UTC generation time, paths, sizes, SHA-256 hashes, selected sheets, header mappings, normalization policy, findings and status. Check includes the contract digest and version. Reconciliation adds keys, calculation settings, totals, difference and status counts. Preserve the corresponding files and contract alongside the report to reproduce the calculation. Hashes identify bytes and do not authenticate the publisher.

HTML is self-contained and script-free. Sensitive header matches and strong identifier-shaped values (phone, email, IBAN, card, token and leading-zero ten-digit IDs) suppress extrema and totals, exclude key suggestions, mask key labels and prevent sensitive reconciliation metrics. Declare domain-specific columns with repeatable `--sensitive-column NAME` or `sensitive: true` in a contract. No cell samples are exported. **Review headers and paths before sharing.** Automatic rules can still miss sensitive columns. Reports expose metadata, aggregate counts, contract metric descriptions and non-sensitive group values. See [Security](SECURITY.md).

## Scope and limitations

Generic data-quality frameworks can also validate schemas and rules. This CLI packages a narrower workflow around local spreadsheets, Persian and Jalali parsing, paired comparisons, and portable evidence for each run.

One table per run per input, cached formula results only, naive datetimes, heuristic locale parsing and heuristic renames. Inferred keys are suggestions. High distinct counts and large group sets increase memory use. No automatic repairs, database connections, hosting, dashboards, telemetry, uploads or AI calls. See [Assumptions](ASSUMPTIONS.md) for matching rules and boundaries.

## Roadmap

Explicit locale selection, independent left and right worksheet selectors, and versioned JSON schemas for downstream evidence review.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [Apache-2.0](LICENSE)

## Benchmark

Run `python scripts/benchmark.py` after installation. It creates a synthetic 100,000 × 20 CSV and reports end-to-end profile/check wall time and peak child RSS on Unix. Publish only numbers measured on the stated machine and Python version.
