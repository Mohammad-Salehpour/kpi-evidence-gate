"""Measure end-to-end CLI wall time, excluding fixture creation."""

import csv
import resource
import subprocess
import tempfile
import time
from pathlib import Path

import yaml


def benchmark(root):
    names = ["id"] + [f"amount_{i}" for i in range(1, 20)]
    path = root / "benchmark.csv"
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(names)
        for i in range(100000):
            w.writerow([i] + [(i * 31 + j) % 10000 for j in range(19)])
    contract = root / "benchmark.yaml"
    contract.write_text(
        yaml.safe_dump(
            dict(
                version=1,
                dataset=dict(name="benchmark", owner="analytics"),
                columns=[dict(name=n, type="integer", required=True, min=0) for n in names],
                keys=[["id"]],
                metrics=[
                    dict(
                        name="total",
                        column=names[1],
                        aggregation="sum",
                        definition="Sum of amounts",
                        unit="units",
                    )
                ],
            )
        ),
        encoding="utf8",
    )
    for cmd, args in [("profile", []), ("check", ["--contract", contract])]:
        start = time.perf_counter()
        subprocess.run(
            ["kpi-gate", cmd, path, *args, "--json", root / "result.json"], check=True
        )
        peak_mib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
        print(
            cmd,
            round(time.perf_counter() - start, 3),
            "seconds",
            round(peak_mib, 1),
            "MiB peak child RSS",
            flush=True,
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        benchmark(Path(tmp))
