"""Time blood-etl, DuckDB and Sling on the same input under the same limits.

Run on Linux with systemd user scopes, GNU time and passwordless sudo to drop the page cache.
Free disk: about three times the input size.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import time

FIELDS = ["id", "name", "city", "status", "note"]
WORKLOADS = ["jsonl", "csv"]
SEED = 20261228
MEMORY_MAX = "512M"
CPU_QUOTA = "100%"


def make_pools(rng):
    names = ["Ada Lovelace", "Grace Hopper", "Alan Turing", "Katherine Johnson", "Zoë Müller"]
    cities = ["Zürich", "Oslo", "Lima", "Osaka", "São Paulo", "Accra"]
    statuses = ["active", "paused", "closed", "new"]
    letters = "abcdefghijklmnopqrstuvwxyz     "
    notes = ["".join(rng.choices(letters, k=150)).strip() for _ in range(997)]
    notes += ['said "hello, world", then left', "a,b,c and a back\\slash"]
    return names, cities, statuses, notes


def generate(work, size_bytes):
    rng = random.Random(SEED)
    names, cities, statuses, notes = make_pools(rng)
    paths = {name: work / f"input.{name}" for name in WORKLOADS}
    expected = hashlib.sha256()
    rows = written = 0
    with paths["jsonl"].open("w", encoding="utf-8") as jsonl, \
            paths["csv"].open("w", encoding="utf-8", newline="") as table:
        writer = csv.writer(table, quoting=csv.QUOTE_ALL, lineterminator="\n")
        while written < size_bytes:
            rows += 1
            values = [f"{rows:010}", f"  {rng.choice(names)}  ", rng.choice(cities),
                      rng.choice(statuses), rng.choice(notes)]
            line = json.dumps(dict(zip(FIELDS, values)), ensure_ascii=False,
                              separators=(",", ":")) + "\n"
            jsonl.write(line)
            writer.writerow(values)
            written += len(line.encode())
            values[1] = values[1].strip(" ")
            expected.update(("\x1f".join(values) + "\n").encode())
    return paths, dict(rows=rows, digest=expected.hexdigest(),
                       bytes={name: path.stat().st_size for name, path in paths.items()})


def blood_command(tools, workload, source, out):
    columns = [dict(field=field, alias=field, trim=field == "name", required=True)
               for field in FIELDS]
    plan = dict(version=1, input=str(source), directory=str(out), format=workload,
                output="jsonl", columns=columns)
    config = out.parent / "plan.json"
    config.write_text(json.dumps(plan))
    return [tools.blood, "run", str(config)]


def duckdb_command(tools, workload, source, out):
    types = ", ".join(f"'{field}': 'VARCHAR'" for field in FIELDS)
    if workload == "jsonl":
        read = f"read_json('{source}', format='newline_delimited', columns={{{types}}})"
    else:
        read = (f"read_csv('{source}', header=false, auto_detect=false, delim=',', quote='\"', "
                f"escape='\"', columns={{{types}}})")
    select = ", ".join("trim(name) AS name" if field == "name" else field for field in FIELDS)
    query = (f"SET threads=1; SET memory_limit='384MB'; SET temp_directory='{out.parent}/spill'; "
             f"COPY (SELECT {select} FROM {read}) TO '{out}/part-0.jsonl' (FORMAT JSON);")
    return [tools.duckdb, "-c", query]


def sling_command(tools, workload, source, out):
    options = dict(format="jsonlines", flatten=True)
    if workload == "csv":
        source = source.with_name("headed.csv")
        options = dict(format="csv", header=True)
    return [tools.sling, "run", "--src-stream", f"file://{source}",
            "--src-options", json.dumps(options),
            "--tgt-object", f"file://{out}/part-0.jsonl",
            "--tgt-options", json.dumps(dict(format="jsonlines", file_max_bytes=0)),
            "--transforms", json.dumps(dict(name=["trim_space"]))]


def add_header(source):
    with source.with_name("headed.csv").open("wb") as headed, source.open("rb") as stream:
        headed.write((",".join(FIELDS) + "\n").encode())
        shutil.copyfileobj(stream, headed, 1 << 20)


def tool_environment(tools):
    return dict(os.environ, HOME=str(tools.work / "home"), SLING_DISABLE_TELEMETRY="true",
                GOMAXPROCS="1")


COMMANDS = dict(blood=blood_command, duckdb=duckdb_command, sling=sling_command)
MACHINE_KEYS = ["kernel", "cpus", "memory_max", "cpu_quota", "cpu_max_in_scope", "seed", "order",
                "page_cache"]
TOOL_KEYS = dict(blood=["blood_etl_sha256"], duckdb=["duckdb", "duckdb_settings"],
                 sling=["sling", "sling_settings"])


def part_paths(out):
    return sorted(out.glob("part-*.jsonl"), key=lambda path: int(path.stem.split("-")[1]))


def raw_digest(paths):
    digest = hashlib.sha256()
    for path in paths:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
    return digest.hexdigest()


def check_rows(paths, expected):
    digest = hashlib.sha256()
    rows = 0
    for path in paths:
        with path.open("rb") as stream:
            for line in stream:
                record = json.loads(line)
                if sorted(record) != sorted(FIELDS):
                    return f"row {rows + 1} has fields {sorted(record)}"
                values = [record[field] for field in FIELDS]
                if not all(isinstance(value, str) for value in values):
                    return f"row {rows + 1} changed a string type: {values[:2]}"
                digest.update(("\x1f".join(values) + "\n").encode())
                rows += 1
    if rows != expected["rows"]:
        return f"{rows} rows instead of {expected['rows']}"
    return "match" if digest.hexdigest() == expected["digest"] else "values differ"


def scoped(command):
    return ["systemd-run", "--user", "--scope", "-q", "-p", f"MemoryMax={MEMORY_MAX}",
            "-p", "MemorySwapMax=0", "-p", f"CPUQuota={CPU_QUOTA}", *command]


def measure(tools, tool, workload, source):
    attempt = tools.work / "attempt"
    shutil.rmtree(attempt, ignore_errors=True)
    out = attempt / "out"
    out.mkdir(parents=True)
    command = COMMANDS[tool](tools, workload, source, out)
    timing = attempt / "time"
    subprocess.run(["sudo", "-n", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"],
                   check=True)
    load = os.getloadavg()[0]
    with (attempt / "log").open("wb") as log:
        code = subprocess.run(scoped(["/usr/bin/time", "-o", str(timing), "-f", "%e %U %S %M",
                                      *command]), stdout=log, stderr=log,
                              env=tool_environment(tools), cwd=attempt).returncode
    started = time.monotonic()
    os.sync()
    sync_seconds = time.monotonic() - started
    seconds, user, system, rss = timing.read_text().split()[-4:]
    result = dict(exit=code, seconds=float(seconds), sync_seconds=round(sync_seconds, 2),
                  user_seconds=float(user), system_seconds=float(system), rss_kib=int(rss),
                  load_before=round(load, 2))
    if code != 0:
        result["error"] = (attempt / "log").read_text(errors="replace")[-1500:]
    return result, part_paths(out)


def summarize(runs):
    summary = {}
    for run in runs:
        summary.setdefault((run["workload"], run["tool"]), []).append(run)
    rows = []
    for (workload, tool), group in summary.items():
        good = [run for run in group if run["exit"] == 0 and run["output"] == "match"]
        row = dict(workload=workload, tool=tool, runs=len(group), correct=len(good))
        if good:
            seconds = [run["seconds"] for run in good]
            row.update(median_seconds=statistics.median(seconds), min_seconds=min(seconds),
                       max_seconds=max(seconds),
                       median_with_sync=round(statistics.median(
                           run["seconds"] + run["sync_seconds"] for run in good), 2),
                       max_rss_kib=max(run["rss_kib"] for run in good))
        rows.append(row)
    return rows


def version(command):
    done = subprocess.run(command, capture_output=True, text=True)
    return (done.stdout + done.stderr).strip()[-200:]


def read_memory():
    return Path("/proc/meminfo").read_text().splitlines()[0]


def describe_machine():
    quota = subprocess.run(scoped(["sh", "-c",
                                   'cat /sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)/cpu.max']),
                           capture_output=True, text=True, check=True).stdout.strip()
    return dict(kernel=platform.release(), cpus=os.cpu_count(), memory=read_memory(),
                memory_max=MEMORY_MAX, cpu_quota=CPU_QUOTA, cpu_max_in_scope=quota, seed=SEED,
                order="rotated each round", page_cache="dropped before every run")


def describe_blood(tools):
    return dict(blood_etl_sha256=raw_digest([Path(tools.blood)]))


def describe_duckdb(tools):
    return dict(duckdb=version([tools.duckdb, "--version"]),
                duckdb_settings="threads=1, memory_limit=384MB")


def describe_sling(tools):
    done = subprocess.run([tools.sling, "--version"], capture_output=True, text=True,
                          env=tool_environment(tools))
    return dict(sling=(done.stdout + done.stderr).strip()[-200:], sling_settings="GOMAXPROCS=1")


DESCRIPTIONS = dict(blood=describe_blood, duckdb=describe_duckdb, sling=describe_sling)


def describe(tools):
    environment = describe_machine()
    for name in tools.names:
        environment.update(DESCRIPTIONS[name](tools))
    return environment


def read_previous(path):
    try:
        previous = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise SystemExit(f"Cannot resume: the report {path} is unreadable: {error}")
    sections = dict(environment=dict, input=dict, runs=list)
    if not isinstance(previous, dict) or any(
            not isinstance(previous.get(key), kind) for key, kind in sections.items()):
        raise SystemExit(f"Cannot resume: {path} is not a report of this benchmark")
    return previous


def check_compatible(previous, current, names):
    if previous["input"] != current["input"]:
        raise SystemExit("Cannot resume: the input differs from the earlier report. "
                         "Use the same --size-mib or a new --report")
    for key in MACHINE_KEYS + [key for name in names for key in TOOL_KEYS[name]]:
        if key not in previous["environment"]:
            raise SystemExit(f"Cannot resume: the earlier report does not record {key}. "
                             "Use a new --report")
        if previous["environment"][key] != current["environment"][key]:
            raise SystemExit(f"Cannot resume: {key} differs from the earlier report. "
                             "Use a new --report")


def load_report(tools, expected):
    report = dict(environment=describe(tools), input=expected, runs=[])
    if not tools.resume or not tools.report.exists():
        return report
    previous = read_previous(tools.report)
    check_compatible(previous, report, tools.names)
    return previous


def resolve_tool(parser, tools, name):
    given = getattr(tools, name)
    if given is None:
        parser.error(f"--{name} is required because {name} is selected")
    path = Path(given).resolve()
    if not path.is_file() or not os.access(path, os.X_OK):
        parser.error(f"--{name} is not an executable file: {given}")
    setattr(tools, name, str(path))


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in COMMANDS:
        parser.add_argument(f"--{name}", help=f"path of {name}, needed when it is selected")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--size-mib", type=int, default=2048)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--workload", choices=WORKLOADS, action="append")
    parser.add_argument("--tool", choices=list(COMMANDS), action="append",
                        help="repeat to select tools, default all")
    parser.add_argument("--resume", action="store_true", help="keep the runs already in --report")
    tools = parser.parse_args()
    tools.work = tools.work.resolve()
    tools.names = list(dict.fromkeys(tools.tool or COMMANDS))
    for name in tools.names:
        resolve_tool(parser, tools, name)
    return tools


def main():
    tools = parse_arguments()
    (tools.work / "home").mkdir(parents=True, exist_ok=True)
    paths, expected = generate(tools.work, tools.size_mib * 1024 * 1024)
    names = tools.names
    if "sling" in names:
        add_header(paths["csv"])
    report = load_report(tools, expected)
    finished = {(run["workload"], run["tool"], run["run"]) for run in report["runs"]}
    verified = {}
    for workload in tools.workload or WORKLOADS:
        for number in range(tools.runs):
            shift = number % len(names)
            for tool in names[shift:] + names[:shift]:
                if (workload, tool, number) in finished:
                    continue
                result, parts = measure(tools, tool, workload, paths[workload])
                output = "failed"
                if result["exit"] == 0:
                    digest = raw_digest(parts)
                    result["output_bytes"] = sum(path.stat().st_size for path in parts)
                    key = (workload, tool, digest)
                    if key not in verified:
                        verified[key] = check_rows(parts, expected)
                    output = verified[key]
                report["runs"].append(dict(workload=workload, tool=tool, run=number,
                                           output=output, **result))
                report["summary"] = summarize(
                    [run for run in report["runs"] if run["tool"] in names])
                tools.report.write_text(json.dumps(report, indent=1) + "\n")
                print(workload, tool, number, result["seconds"], "s", output, flush=True)
    shutil.rmtree(tools.work / "attempt", ignore_errors=True)
    report["summary"] = summarize([run for run in report["runs"] if run["tool"] in names])
    tools.report.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    main()
