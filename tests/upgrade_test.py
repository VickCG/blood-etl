"""Interrupt the previous release, resume with this build and compare every published row.

Also check that the previous release leaves a large job of this build untouched. Linux with
strace. Run: python3 tests/upgrade_test.py ./blood-etl PREVIOUS_RELEASE_BINARY
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

CURRENT = Path(sys.argv[1]).resolve()
PREVIOUS = Path(sys.argv[2]).resolve()
ROWS = 60_000
PADDING = "n" * 600
KILLS = [1, 3, 4, 20, 47]


def run(binary, arguments, root, kill_at=None):
    command = [str(binary), *arguments]
    if kill_at:
        command = ["strace", "-f", "-qq", "-o", os.devnull, "-e", "trace=renameat",
                   "-e", f"inject=renameat:signal=KILL:when={kill_at}", *command]
    return subprocess.run(command, cwd=root, capture_output=True, timeout=300).returncode


def interrupt(arguments, root, kill_at):
    code = run(PREVIOUS, arguments, root, kill_at)
    assert code in (-9, 137), ("previous release was not interrupted", arguments, kill_at, code)


def write_inputs(root):
    with (root / "input.jsonl").open("w") as stream:
        for number in range(1, ROWS + 1):
            name = None if number % 911 == 0 else f" name {number} {PADDING}"
            stream.write(json.dumps(dict(id=number, name=name)) + "\n")
    with (root / "input.csv").open("w") as stream:
        for number in range(1, ROWS + 1):
            stream.write(f'{number},"name, {number} {PADDING}"\n')


def columns(*names):
    return [dict(field=n, alias=n, trim=True, required=True) for n in names]


def pipeline_plans():
    plain = dict(version=1, input="input.jsonl", directory="out", format="jsonl", output="jsonl",
                 columns=columns("name"))
    quoted = dict(plain, input="input.csv", format="csv", output="csv",
                  columns=columns("id", "name"))
    typed = dict(header=False, plan=dict(plain, version=2, columns=columns("id", "name")), rules=[
        dict(kind="integer", casing="keep", fallback=None, equals=None),
        dict(kind="string", casing="upper", fallback=None, equals=None)])
    return dict(strings_jsonl=plain, strings_csv=quoted, typed=typed)


def reset(directory):
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir()


def published(out):
    rows = {}
    for prefix in ("part", "reject"):
        paths = sorted(out.glob(prefix + "-*"), key=lambda p: int(p.name.split("-")[1].split(".")[0]))
        rows[prefix] = b"".join(p.read_bytes() for p in paths)
    state = json.loads((out / "manifest.json").read_text())
    counts = {k: state.get(k) for k in ("rows", "rejected", "filtered", "offset", "complete")}
    return rows, counts


def check_resume(root, arguments, kills):
    out = root / "out"
    reset(out)
    success = run(CURRENT, arguments, root)
    assert success in (0, 3), (arguments, success)
    expected = published(out)
    for kill_at in [*kills, None]:
        reset(out)
        if kill_at:
            interrupt(arguments, root, kill_at)
        else:
            assert run(PREVIOUS, arguments, root) == success
        assert run(CURRENT, arguments, root) == success, (arguments, kill_at, "resume refused")
        assert published(out) == expected, (arguments, kill_at, "resumed output differs")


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
    for kill_at in (3, 4, 20):
        reset_job(root)
        interrupt(["run", "job.json"], root, kill_at)
        assert run(CURRENT, ["run", "job.json"], root) == 0, (kill_at, "job resume refused")
        assert stored_rows(root) == expected, (kill_at, "job rows differ")


def snapshot(out):
    return {path.name: path.read_bytes() for path in out.iterdir()}


def check_downgrade_refusal(root):
    out = root / "out"
    reset(out)
    assert run(CURRENT, ["run", "plan.json"], root) in (0, 3)
    before = snapshot(out)
    assert max(len(data) for data in before.values()) > 10 * 1024 * 1024
    assert run(PREVIOUS, ["run", "plan.json"], root) == 1
    assert snapshot(out) == before, "previous release changed a directory it refused"


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        write_inputs(root)
        for name, plan in pipeline_plans().items():
            (root / "plan.json").write_text(json.dumps(plan))
            check_resume(root, ["run", "plan.json"], KILLS)
            check_downgrade_refusal(root)
            print("resumed", name, flush=True)
        check_resume(root, ["run", "input.jsonl", "out"], [4, 20])
        check_job_resume(root)
    print("PASS: jobs of the previous release resume, and it refuses large jobs of this build")


if __name__ == "__main__":
    main()
