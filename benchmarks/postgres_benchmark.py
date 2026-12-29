"""CSV and JSONL to PostgreSQL columns, end to end on a private cluster with synthetic data.

Run: python3 benchmarks/postgres_benchmark.py --rows 500000 ./blood-etl [other-blood-etl ...]
Needs initdb, pg_ctl, psql and GNU time. Peak RSS is the largest single process of the run,
including client processes such as psql, and excludes the PostgreSQL server.
"""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

SCHEMA = "CREATE TABLE stores(id bigint PRIMARY KEY, name text, visits integer, price numeric(12,2))"
CHECK = "SELECT count(*) || ' ' || sum(visits) || ' ' || sum(price) FROM stores"


def row(number):
    return number, f"store number {number:012d} on the synthetic street", number % 1000, "12.50"


def write_sources(root, rows):
    with open(root / "stores.csv", "w") as table, open(root / "stores.jsonl", "w") as lines:
        table.write("id,name,visits,price\n")
        for number in range(1, rows + 1):
            key, name, visits, price = row(number)
            table.write(f"{key},{name},{visits},{price}\n")
            lines.write(json.dumps(dict(id=key, name=name, visits=visits, price=price)) + "\n")


def write_job(root, source, state):
    columns = dict(id=dict(type="integer"), name=dict(), visits=dict(type="integer"),
                   price=dict(type="decimal"))
    header = source == "csv"
    job = dict(version=3, source=dict(format=source, path=f"stores.{source}", header=header),
               target=dict(type="postgres", table="stores"), state=state, columns=columns)
    (root / "job.json").write_text(json.dumps(job))


def measure(database, binary, source, label):
    database.sql("TRUNCATE stores")
    database.sql("CHECKPOINT")
    write_job(database.root, source, label)
    command = ["/usr/bin/time", "-f", "%M", binary, "run", "job.json"]
    started = time.monotonic()
    result = subprocess.run(command, cwd=database.root, env=database.env, capture_output=True,
                            text=True, check=True)
    elapsed = time.monotonic() - started
    subprocess.run(["rm", "-rf", label], cwd=database.root, check=True)
    return elapsed, int(result.stderr.split()[-1]), database.sql(CHECK)


def expected_totals(rows):
    visits = sum(number % 1000 for number in range(1, rows + 1))
    return f"{rows} {visits} {rows * 12.5:.2f}"


def report(database, binaries, source, options):
    """Binaries alternate within each round so that host load drifts across all of them."""
    runs = {binary: [] for binary in binaries}
    for number in range(options.runs):
        order = binaries if number % 2 == 0 else binaries[::-1]
        for binary in order:
            runs[binary].append(measure(database, binary, source, f"state-{number}"))
    for binary, measured in runs.items():
        assert all(totals == expected_totals(options.rows) for _, _, totals in measured), measured
        seconds = [elapsed for elapsed, _, _ in measured]
        print(json.dumps(dict(
            binary=Path(binary).name, source=source, rows=options.rows,
            seconds=[round(value, 3) for value in seconds],
            median_seconds=round(statistics.median(seconds), 3),
            peak_rss_kib=max(rss for _, rss, _ in measured))), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=500_000)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("binaries", nargs="+")
    options = parser.parse_args()
    binaries = [str(Path(binary).resolve()) for binary in options.binaries]
    sys.argv = [sys.argv[0], binaries[0]]

    from connector_test import private_cluster

    with private_cluster() as database:
        database.sql(SCHEMA)
        write_sources(database.root, options.rows)
        for source in ("csv", "jsonl"):
            report(database, binaries, source, options)


if __name__ == "__main__":
    main()
