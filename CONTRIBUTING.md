# Contributing

Use Python 3.11 or 3.12 in an activated virtual environment from the project root.

```bash
python -m pip install -e ".[dev]"
python -m pytest
ruff check .
ruff format --check .
```

Run python scripts/generate_examples.py when changing fixtures. Run python scripts/benchmark.py for changes to the row processing path. Tests use only local synthetic files. Keep generated environments and local reports out of commits.

Describe the discrepancy, expected behavior, exit codes and evidence changes in the pull request. Include a synthetic regression test and update both README files for user-facing changes. Check redaction across all outputs. Document dependency provenance and license compatibility. Contributions are under Apache-2.0.
