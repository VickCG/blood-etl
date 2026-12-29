"""Compare Blood builds and DuckDB on identical input under one CPU, 512 MiB and no swap.

Run only on a disposable Linux benchmark host: cold runs drop the page cache of the whole machine.
Needs systemd user scopes, GNU time and passwordless sudo.

    python3 benchmarks/baseline_benchmark.py --blood head=/path/blood-etl --duckdb duckdb \\
        --work DIR --report report.json --size-mb 1000 --runs 5 --case full --case mixed
"""
import argparse
from decimal import Decimal
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import time

from baseline_cases import all_cases

DUCKDB_SETTINGS = "SET threads=1; SET memory_limit='384MB';"
LIMITS = ["-p", "MemoryMax=512M", "-p", "MemorySwapMax=0", "-p", "CPUQuota=100%"]
MEASURE = ('group=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)\n'
           '/usr/bin/time -o time -f "%e %U %S %M" "$@" >stdout 2>stderr\n'
           'code=$?\ncat "$group/memory.peak" >peak\nexit $code\n')


def read_digest(paths):
    digest = hashlib.sha256()
    for path in paths:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
    return digest.hexdigest()


def part_paths(out):
    return sorted(out.glob("part-*.jsonl"), key=lambda path: int(path.stem.split("-")[1]))


def output_lines(paths):
    for path in paths:
        with path.open("rb") as stream:
            yield from stream


def verify(paths, expected):
    rows = 0
    for line, wanted in itertools.zip_longest(output_lines(paths), expected):
        if line is None or wanted is None:
            return f"row count differs at row {rows + 1}"
        actual = json.loads(line, parse_float=Decimal)
        if actual != wanted or list(actual) != list(wanted):
            return f"row {rows + 1} differs"
        rows += 1
    return "match"


class Bench:
    def __init__(self, options):
        self.options = options
        self.work = options.work.resolve()
        self.engines = dict(entry.split("=", 1) for entry in options.blood)
        if options.duckdb:
            self.engines["duckdb"] = shutil.which(options.duckdb) or options.duckdb
        self.verified = {}

    def command(self, engine, case, source, out):
        if engine == "duckdb":
            query = (f"{DUCKDB_SETTINGS} SET temp_directory='{out.parent}/spill'; "
                     f"COPY ({case.select(source)}) TO '{out}/part-0.jsonl' (FORMAT JSON);")
            return [self.engines[engine], "-c", query]
        plan = out.parent / "plan.json"
        plan.write_text(json.dumps(case.plan(source, out)))
        return [str(Path(self.engines[engine]).resolve()), "run", str(plan)]

    def prepare_cache(self, source):
        if self.options.cache == "cold":
            subprocess.run(["sudo", "-n", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"],
                           check=True)
            return
        os.sync()
        read_digest([source])

    def run_once(self, engine, case, source):
        attempt = self.work / "attempt"
        shutil.rmtree(attempt, ignore_errors=True)
        out = attempt / "out"
        out.mkdir(parents=True)
        command = self.command(engine, case, source, out)
        self.prepare_cache(source)
        return self.run_limited(command, attempt), part_paths(out)

    def run_limited(self, command, attempt):
        code = subprocess.run(["systemd-run", "--user", "--scope", "-q", *LIMITS,
                               "sh", "-c", MEASURE, "sh", *command], cwd=attempt).returncode
        started = time.monotonic()
        os.sync()
        sync_seconds = round(time.monotonic() - started, 3)
        seconds, user, system, rss = (attempt / "time").read_text().split()[-4:]
        result = dict(exit=code, seconds=float(seconds), sync_seconds=sync_seconds,
                      user_seconds=float(user), system_seconds=float(system), rss_kib=int(rss),
                      cgroup_peak_bytes=int((attempt / "peak").read_text()))
        if code != 0:
            result["error"] = (attempt / "stderr").read_text(errors="replace")[-500:]
        return result

    def check(self, case, count, parts):
        key = (case.name, count, read_digest(parts))
        if key not in self.verified:
            self.verified[key] = verify(parts, case.expected(count))
        return self.verified[key]

    def measure(self, engine, case, context):
        source, count, number = context
        result, parts = self.run_once(engine, case, source)
        output = self.check(case, count, parts) if result["exit"] == 0 else "failed"
        written = sum(path.stat().st_size for path in parts)
        return dict(case=case.name, engine=engine, run=number, rows=count,
                    input_bytes=source.stat().st_size, output_bytes=written, output=output,
                    **result)


def summarize(runs):
    groups = {}
    for run in runs:
        groups.setdefault((run["case"], run["engine"]), []).append(run)
    rows = []
    for (case, engine), group in groups.items():
        good = [run for run in group if run["output"] == "match"]
        row = dict(case=case, engine=engine, runs=len(group), verified=len(good))
        if good:
            seconds = [run["seconds"] for run in good]
            median = statistics.median(seconds)
            row.update(median_seconds=median, min_seconds=min(seconds), max_seconds=max(seconds),
                       median_sync_seconds=statistics.median(r["sync_seconds"] for r in good),
                       input_mb_per_second=round(good[0]["input_bytes"] / 1e6 / max(median, 0.01), 1),
                       rows_per_second=round(good[0]["rows"] / max(median, 0.01)),
                       max_rss_kib=max(run["rss_kib"] for run in good),
                       max_cgroup_peak_bytes=max(run["cgroup_peak_bytes"] for run in good))
        rows.append(row)
    return rows


def speedups(summary):
    medians = {(row["case"], row["engine"]): row.get("median_seconds") for row in summary}
    ratios = {}
    for (case, engine), seconds in medians.items():
        duckdb = medians.get((case, "duckdb"))
        if engine != "duckdb" and seconds and duckdb:
            ratios[f"{case} {engine}"] = round(duckdb / seconds, 2)
    return ratios


def command_text(command):
    done = subprocess.run(command, capture_output=True, text=True)
    return (done.stdout + done.stderr).strip()


def describe(bench):
    cpu = [line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
           if line.startswith("model name")]
    flags = dict(kernel=platform.release(), cpus=os.cpu_count(), cpu_model=cpu[0] if cpu else "",
                 memory=Path("/proc/meminfo").read_text().splitlines()[0],
                 free_bytes=shutil.disk_usage(bench.work).free,
                 filesystem=command_text(["findmnt", "-no", "FSTYPE,SOURCE", "-T", str(bench.work)]),
                 limits=LIMITS[1::2], cache=bench.options.cache, order="rotated each round",
                 duckdb_settings=DUCKDB_SETTINGS)
    flags["executables"] = {name: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                            for name, path in bench.engines.items()}
    if "duckdb" in bench.engines:
        flags["duckdb_version"] = command_text([bench.engines["duckdb"], "--version"])
    return flags


def run_case(bench, case, report):
    count = max(bench.options.size_mb * 1_000_000 // case.row_bytes, 1)
    source = bench.work / f"input-{case.name}-{count}.{case.source_format}"
    if not source.exists():
        case.write(source, count)
    report["queries"][case.name] = case.select(Path("INPUT"))
    names = list(bench.engines)
    if case.name.startswith("wide-"):
        names = [name for name in names if name not in bench.options.strict_only]
    for number in range(bench.options.runs):
        shift = number % len(names)
        for engine in names[shift:] + names[:shift]:
            run = bench.measure(engine, case, (source, count, number))
            report["runs"].append(run)
            report["summary"] = summarize(report["runs"])
            report["speedup_over_duckdb"] = speedups(report["summary"])
            bench.options.report.write_text(json.dumps(report, indent=1) + "\n")
            print(case.name, engine, number, run["seconds"], "s", run["output"], flush=True)
    if not bench.options.keep_input:
        source.unlink()


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", action="append", required=True, metavar="LABEL=PATH")
    parser.add_argument("--duckdb")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--size-mb", type=int, default=100)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--cache", choices=["cold", "warm"], default="cold")
    parser.add_argument("--case", action="append", choices=sorted(all_cases()))
    parser.add_argument("--strict-only", action="append", default=[], metavar="LABEL",
                        help="a build without column selection, left out of the wide cases")
    parser.add_argument("--keep-input", action="store_true")
    return parser.parse_args()


def main():
    options = parse_arguments()
    bench = Bench(options)
    bench.work.mkdir(parents=True, exist_ok=True)
    cases = all_cases()
    report = dict(environment=describe(bench), queries={}, runs=[])
    for name in options.case or ["full", "mixed"]:
        run_case(bench, cases[name], report)
    shutil.rmtree(bench.work / "attempt", ignore_errors=True)
    print(json.dumps(dict(summary=report["summary"],
                          speedup=report["speedup_over_duckdb"]), indent=1))
    if any(row["verified"] != row["runs"] for row in report["summary"]):
        raise SystemExit("Some runs failed or produced different records")


if __name__ == "__main__":
    main()
