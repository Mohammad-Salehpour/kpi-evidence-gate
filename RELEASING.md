# Releasing

Releases use PyPI Trusted Publishing from GitHub Actions. Do not store a
long-lived PyPI token in this repository or in GitHub Secrets.

## One-time setup

Create two GitHub environments:

- `testpypi`
- `pypi`

Add required-reviewer protection to both environments when available.

Register a pending publisher on TestPyPI and on PyPI with these exact values:

- Project name: `kpi-gate`
- Owner: `Mohammad-Salehpour`
- Repository name: `kpi-evidence-gate`
- Workflow name: `publish.yml`
- Environment name: `testpypi` on TestPyPI and `pypi` on PyPI

## Trial release

1. Confirm CI is green on `main`.
2. Run the **Publish package** workflow manually with target `testpypi`.
3. Approve the `testpypi` environment deployment.
4. Install from TestPyPI in a fresh virtual environment and run the demo.
5. Do not reuse the same version for a corrected trial; bump the version.

## Public release

1. Update the version and `CHANGELOG.md`.
2. Confirm CI is green and the release commit is on `main`.
3. Create a GitHub Release from the matching version tag.
4. Approve the `pypi` environment deployment.
5. Install `kpi-gate` from PyPI in a fresh virtual environment and run the demo.
