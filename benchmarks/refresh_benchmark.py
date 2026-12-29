"""Time the addition of one monthly file to a history, against DuckDB doing the same work.

Run only on a disposable Linux benchmark host: the page cache is dropped before every timed run.
Needs systemd user scopes, GNU time, passwordless sudo and sha256sum.
"""
import argparse
import json
from pathlib import Path
import random
import shutil
import statistics

from baseline_benchmark import DUCKDB_SETTINGS, Bench, describe, output_lines, part_paths, verify
from baseline_cases import SuiteCase
from suite_benchmark import make_row

CASE = SuiteCase("mixed")


def partition_rows(number, rows):
    rng = random.Random(number)
    for index in range(number * rows, (number + 1) * rows):
        yield make_row(index, rng)


def write_partition(path, number, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        for values in partition_rows(number, rows):
            stream.write(",".join(values) + "\n")


def write_collection(work, names):
    document = CASE.plan(Path(""), Path("state"))
    document["plan"]["input"] = ""
    (work / "collection.json").write_text(json.dumps(dict(document, partitions=names)))


def timed(bench, command):
    """Run a command in the attempt directory under the limits and return its measurements."""
    attempt = bench.work / "attempt"
    shutil.rmtree(attempt, ignore_errors=True)
    attempt.mkdir()
    bench.prepare_cache(bench.work / "collection.json")
    result = bench.run_limited(command, attempt)
    if result["exit"] != 0:
        raise SystemExit(f"{command[0]} failed: {result.get('error')}")
    return result, (attempt / "stdout").read_text()


def refresh(bench, names):
    write_collection(bench.work, names)
    command = ["sh", "-c", 'cd "$1" && exec "$2" refresh collection.json', "sh", str(bench.work),
               bench.blood]
    result, output = timed(bench, command)
    return dict(result, report=json.loads(output))


def duckdb_copy(bench, sources, out):
    selects = " UNION ALL ".join(CASE.select(source) for source in sources)
    query = (f"{DUCKDB_SETTINGS} SET temp_directory='{bench.work}/spill'; "
             f"COPY ({selects}) TO '{out}' (FORMAT JSON);")
    return [bench.duckdb, "-c", query]


def duckdb_incremental(bench, history, added):
    out = bench.work / "duckdb-new.jsonl"
    copied, _ = timed(bench, duckdb_copy(bench, [added], out))
    hashed, _ = timed(bench, ["sha256sum", *map(str, history)])
    return dict(transform_seconds=copied["seconds"], verify_history_seconds=hashed["seconds"],
                rss_kib=max(copied["rss_kib"], hashed["rss_kib"]),
                written_bytes=out.stat().st_size)


def duckdb_full(bench, sources):
    out = bench.work / "duckdb-full.jsonl"
    result, _ = timed(bench, duckdb_copy(bench, sources, out))
    return dict(seconds=result["seconds"], rss_kib=result["rss_kib"],
                written_bytes=out.stat().st_size)


def published_paths(state):
    index = json.loads((state / "generation.json").read_text())
    paths = []
    for partition in index["partitions"]:
        paths += part_paths(state / partition["directory"])
    return paths


def expected_records(partitions, rows):
    for number in range(partitions):
        yield from CASE.expect(partition_rows(number, rows))


def measure_round(bench, names, rows):
    state = bench.work / "state"
    shutil.rmtree(state, ignore_errors=True)
    state.mkdir()
    history, added = names[:-1], names[-1]
    sources = [bench.work / name for name in names]
    return dict(
        first=refresh(bench, history), append=refresh(bench, names), unchanged=refresh(bench, names),
        duckdb_incremental=duckdb_incremental(bench, sources[:-1], sources[-1]),
        duckdb_full=duckdb_full(bench, sources), added=added)


def medians(rounds):
    timings = dict(
        blood_first=[r["first"]["seconds"] for r in rounds],
        blood_append=[r["append"]["seconds"] for r in rounds],
        blood_unchanged=[r["unchanged"]["seconds"] for r in rounds],
        duckdb_new_partition=[r["duckdb_incremental"]["transform_seconds"] for r in rounds],
        duckdb_new_and_history_hash=[
            r["duckdb_incremental"]["transform_seconds"]
            + r["duckdb_incremental"]["verify_history_seconds"] for r in rounds],
        duckdb_full=[r["duckdb_full"]["seconds"] for r in rounds])
    return {name: dict(median=round(statistics.median(values), 3), min=min(values),
                       max=max(values)) for name, values in timings.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", required=True)
    parser.add_argument("--duckdb", default="duckdb")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--partitions", type=int, default=100)
    parser.add_argument("--partition-rows", type=int, default=20_000)
    parser.add_argument("--runs", type=int, default=5)
    options = parser.parse_args()
    bench = Bench(argparse.Namespace(
        work=options.work, blood=[f"blood={options.blood}"], duckdb=options.duckdb, cache="cold"))
    bench.work.mkdir(parents=True, exist_ok=True)
    bench.blood = str(Path(options.blood).resolve())
    bench.duckdb = bench.engines["duckdb"]
    names = [f"p{number:03}.csv" for number in range(options.partitions + 1)]
    for number, name in enumerate(names):
        write_partition(bench.work / name, number, options.partition_rows)
    rounds = [measure_round(bench, names, options.partition_rows) for _ in range(options.runs)]
    produced = dict(blood=published_paths(bench.work / "state"),
                    duckdb=[bench.work / "duckdb-full.jsonl"])
    outputs = {engine: verify(paths, expected_records(len(names), options.partition_rows))
               for engine, paths in produced.items()}
    history_bytes = sum((bench.work / name).stat().st_size for name in names)
    report = dict(environment=describe(bench), partitions=len(names), history_bytes=history_bytes,
                  partition_rows=options.partition_rows, outputs=outputs, medians=medians(rounds),
                  rounds=rounds)
    options.report.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(dict(outputs=outputs, medians=report["medians"],
                          append=rounds[-1]["append"]["report"]), indent=1))
    if set(outputs.values()) != {"match"}:
        raise SystemExit("An engine did not produce the expected records")


if __name__ == "__main__":
    main()
