"""Interrupt the previous release, resume with this build and compare every published row.

Kill points follow the renames the previous release makes. Also check that the previous release
leaves a finished job of this build untouched. Linux with strace and zstd.
Run: python3 tests/upgrade_test.py ./blood-etl PREVIOUS_RELEASE_BINARY
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

CURRENT = Path(sys.argv[1]).resolve()
PREVIOUS = Path(sys.argv[2]).resolve()
ROWS = 60_000
PADDING = "n" * 600
OLD_PART_LIMIT = 10 * 1024 * 1024
EVERY_RENAME_LIMIT = 16


def run(binary, arguments, root, kill_at=None):
    command = [str(binary), *arguments]
    if kill_at:
        command = ["strace", "-f", "-qq", "-o", os.devnull, "-e", "trace=renameat",
                   "-e", f"inject=renameat:signal=KILL:when={kill_at}", *command]
    return subprocess.run(command, cwd=root, capture_output=True, timeout=300).returncode


def interrupt(arguments, root, kill_at):
    code = run(PREVIOUS, arguments, root, kill_at)
    assert code in (-9, 137), ("previous release was not interrupted", arguments, kill_at, code)


def count_renames(arguments, root):
    trace = root / "trace"
    command = ["strace", "-f", "-qq", "-o", str(trace), "-e", "trace=renameat",
               str(PREVIOUS), *arguments]
    code = subprocess.run(command, cwd=root, capture_output=True, timeout=300).returncode
    lines = trace.read_text().splitlines()
    counts = Counter(line.split()[0] for line in lines if "renameat(" in line)
    return code, max(counts.values())


def kill_points(total):
    if total <= EVERY_RENAME_LIMIT:
        return list(range(1, total + 1))
    points = (1, 3, 4, total // 2, total - 1, total)
    return sorted({min(max(point, 1), total) for point in points})


def write_inputs(root):
    with (root / "input.jsonl").open("w") as stream:
        for number in range(1, ROWS + 1):
            name = None if number % 911 == 0 else f" name {number} {PADDING}"
            group = "0" if number % 5 == 0 else "1"
            stream.write(json.dumps(dict(id=number, name=name, group=group)) + "\n")
    with (root / "header.csv").open("w") as stream:
        stream.write("name,group,id\n")
        for number in range(1, ROWS + 1):
            group = "0" if number % 5 == 0 else "1"
            stream.write(f'"name, {number} {PADDING}",{group},{number}\n')
    with (root / "input.csv").open("w") as stream:
        for number in range(1, ROWS + 1):
            stream.write(f'{number},"name, {number} {PADDING}"\n')


def columns(*names):
    return [dict(field=n, alias=n, trim=True, required=True) for n in names]


def rule(kind, casing="keep", equals=None):
    return dict(kind=kind, casing=casing, fallback=None, equals=equals)


def pipeline_plans():
    plain = dict(version=1, input="input.jsonl", directory="out", format="jsonl", output="jsonl",
                 columns=columns("name"))
    quoted = dict(plain, input="input.csv", format="csv", output="csv",
                  columns=columns("id", "name"))
    typed = dict(header=False, plan=dict(plain, version=2, columns=columns("id", "name")),
                 rules=[rule("integer"), rule("string", "upper")])
    selected = dict(plain, version=2, columns=columns("id", "name", "group"))
    filtered = dict(header=False, plan=selected,
                    rules=[rule("integer"), rule("string"), rule("string", equals="1")])
    header = dict(header=True, plan=dict(selected, input="header.csv", format="csv"),
                  rules=filtered["rules"])
    compressed = dict(plain, output="jsonl.zst")
    return dict(strings_jsonl=plain, strings_csv=quoted, typed=typed, typed_filtered=filtered,
                typed_header=header, strings_zstd=compressed)


def reset(directory):
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir()


def published(out):
    rows = {}
    for prefix in ("part", "reject"):
        paths = sorted(out.glob(prefix + "-*"), key=lambda p: int(p.name.split("-")[1].split(".")[0]))
        data = b"".join(p.read_bytes() for p in paths)
        if data and paths[0].suffix == ".zst":
            data = subprocess.run(["zstd", "-dc"], input=data, capture_output=True,
                                  check=True).stdout
        rows[prefix] = data
    state = json.loads((out / "manifest.json").read_text())
    counts = {k: state.get(k) for k in ("rows", "rejected", "filtered", "offset", "complete")}
    return rows, counts


def part_count(out):
    return len(list(out.glob("part-*")))


def check_resume(root, arguments):
    out = root / "out"
    reset(out)
    success = run(CURRENT, arguments, root)
    assert success in (0, 3), (arguments, success)
    expected = published(out)
    reset(out)
    code, total = count_renames(arguments, root)
    assert code == success, (arguments, code, success)
    parts = part_count(out)
    largest = max(p.stat().st_size for p in out.glob("part-*"))
    left = []
    for kill_at in [*kill_points(total), None]:
        reset(out)
        if kill_at:
            interrupt(arguments, root, kill_at)
            left.append(part_count(out))
        else:
            assert run(PREVIOUS, arguments, root) == success
        assert run(CURRENT, arguments, root) == success, (arguments, kill_at, "resume refused")
        assert published(out) == expected, (arguments, kill_at, "resumed output differs")
    print(f"  previous: {parts} parts, kills at renames {kill_points(total)} of {total},"
          f" parts left {left}", flush=True)
    assert parts > 1 and any(0 < count < parts for count in left), "no partial state was tested"
    return largest


def reset_job(root):
    database = root / "target.db"
    database.unlink(missing_ok=True)
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE stores(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    connection.close()
    shutil.rmtree(root / "state", ignore_errors=True)
    plan = dict(version=3, state="state",
                source=dict(format="csv", path="input.csv", header=False),
                target=dict(type="sqlite", path="target.db", table="stores"),
                columns=dict(id=dict(type="integer"), name=dict(type="string")))
    (root / "job.json").write_text(json.dumps(plan))


def stored_rows(root):
    connection = sqlite3.connect(root / "target.db")
    rows = connection.execute("SELECT id, name FROM stores ORDER BY id").fetchall()
    connection.close()
    return rows


def check_job_resume(root):
    reset_job(root)
    assert run(CURRENT, ["run", "job.json"], root) == 0
    expected = stored_rows(root)
    reset_job(root)
    code, total = count_renames(["run", "job.json"], root)
    assert code == 0
    print(f"  previous job: kills at renames {kill_points(total)} of {total}", flush=True)
    for kill_at in kill_points(total):
        reset_job(root)
        interrupt(["run", "job.json"], root, kill_at)
        assert run(CURRENT, ["run", "job.json"], root) == 0, (kill_at, "job resume refused")
        assert stored_rows(root) == expected, (kill_at, "job rows differ")


def snapshot(out):
    return {path.name: path.read_bytes() for path in out.iterdir()}


def check_downgrade(root, expected_code):
    out = root / "out"
    reset(out)
    success = run(CURRENT, ["run", "plan.json"], root)
    assert success in (0, 3)
    before = snapshot(out)
    assert max(len(data) for data in before.values()) > OLD_PART_LIMIT
    code = run(PREVIOUS, ["run", "plan.json"], root)
    assert code == (success if expected_code is None else expected_code), ("downgrade", code)
    assert snapshot(out) == before, "previous release changed a finished directory"


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        write_inputs(root)
        refusal = None
        for name, plan in pipeline_plans().items():
            (root / "plan.json").write_text(json.dumps(plan))
            if run(PREVIOUS, ["validate", "plan.json"], root) != 0:
                print("skipped, unknown to the previous release:", name, flush=True)
                continue
            largest = check_resume(root, ["run", "plan.json"])
            if name == "strings_jsonl" and largest <= OLD_PART_LIMIT:
                refusal = 1
            if not name.endswith("zstd"):
                check_downgrade(root, refusal)
            print("resumed", name, flush=True)
        check_resume(root, ["run", "input.jsonl", "out"])
        print("resumed legacy run", flush=True)
        check_job_resume(root)
        print("resumed csv to sqlite job", flush=True)
    outcome = "refuses" if refusal else "does not change"
    print(f"PASS: previous release jobs resume, and it {outcome} finished jobs of this build")


if __name__ == "__main__":
    main()
