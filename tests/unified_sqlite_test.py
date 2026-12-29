"""One job file from a source to a SQLite table, including kills at every commit boundary."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()
ROWS = 2500
LABEL = "x" * 8000
SYSCALLS = ["renameat", "renameat2", "rename", "fsync", "fdatasync"]


def run(root, *args, code=0, prefix=()):
    result = subprocess.run([*prefix, BINARY, *args], cwd=root, capture_output=True, timeout=120)
    if code is None:
        return result
    assert result.returncode == code, (args, result.returncode, result.stderr, result.stdout)
    return json.loads(result.stdout) if result.stdout else None


def query(root, statement):
    with closing(sqlite3.connect(root / "target.db")) as database:
        with database:
            return database.execute(statement).fetchall()


def rows(root):
    return query(root, "SELECT id, name, visits, typeof(visits) FROM stores ORDER BY id")


def make_job(**changes):
    job = dict(version=3, source=dict(format="csv", path="stores.csv", header=True),
               target=dict(type="sqlite", path="target.db", table="stores"), state="state",
               columns=dict(id=dict(type="integer"), name={"from": "store", "trim": True},
                            visits=dict(type="integer", empty_as_null=True)))
    job.update(changes)
    return job


def prepare(root, lines):
    shutil.rmtree(root / "state", ignore_errors=True)
    (root / "target.db").unlink(missing_ok=True)
    query(root, "CREATE TABLE stores(id INTEGER PRIMARY KEY, name TEXT, visits INTEGER)")
    (root / "stores.csv").write_text("visits,id,store\n" + "".join(lines), encoding="utf-8")
    (root / "job.json").write_text(json.dumps(make_job()))


def source_lines():
    return [f"{'' if number % 5 == 0 else number % 3},{number}, {LABEL} \n"
            for number in range(1, ROWS + 1)]


def expected_rows():
    return [(number, LABEL, None if number % 5 == 0 else number % 3,
             "null" if number % 5 == 0 else "integer") for number in range(1, ROWS + 1)]


def check_complete_run(root):
    prepare(root, source_lines())
    assert run(root, "validate", "job.json") == dict(valid=True)
    assert not (root / "state").exists() and rows(root) == []
    summary = run(root, "run", "job.json")
    assert summary == dict(rows=ROWS, rejected=0, filtered=0, loaded=ROWS, complete=True)
    state = json.loads((root / "state/load.json").read_text())
    assert state["parts"] > 1 and state["last_id"] == ROWS, state
    assert rows(root) == expected_rows()
    query(root, "UPDATE stores SET name = 'edited' WHERE id = 1")
    assert run(root, "run", "job.json") == summary
    assert rows(root)[0][1] == "edited"


def check_refusals(root):
    prepare(root, source_lines())
    run(root, "run", "job.json")
    before = rows(root)
    query(root, "CREATE TABLE other(id INTEGER PRIMARY KEY, name TEXT, visits INTEGER)")
    changes = [dict(target=dict(type="sqlite", path="target.db", table="other")),
               dict(columns=dict(id=dict(type="integer"), name={"from": "store"}))]
    for change in changes:
        (root / "job.json").write_text(json.dumps(make_job(**change)))
        run(root, "run", "job.json", code=1)
        assert rows(root) == before and query(root, "SELECT count(*) FROM other") == [(0,)]
    (root / "job.json").write_text(json.dumps(make_job()))
    with (root / "stores.csv").open("a") as source:
        source.write("1,9999,later\n")
    run(root, "run", "job.json", code=1)
    assert rows(root) == before


def check_later_part(root):
    prepare(root, source_lines())
    query(root, f"CREATE TRIGGER stop BEFORE INSERT ON stores WHEN new.id = {ROWS} "
                "BEGIN SELECT RAISE(ABORT, 'stop'); END")
    run(root, "run", "job.json", code=1)
    loaded = rows(root)
    assert 0 < len(loaded) < ROWS and loaded == expected_rows()[:len(loaded)]
    query(root, "DROP TRIGGER stop")
    assert run(root, "run", "job.json")["loaded"] == ROWS
    assert rows(root) == expected_rows()


def check_rejects_and_order(root):
    prepare(root, ["1,1,a\n", "oops,2,b\n", ",3,c\n"])
    summary = run(root, "run", "job.json", code=3)
    assert (summary["rejected"], summary["loaded"]) == (1, 2), summary
    assert rows(root) == [(1, "a", 1, "integer"), (3, "c", None, "null")]
    prepare(root, ["1,2,a\n", "1,1,b\n"])
    run(root, "run", "job.json", code=1)
    assert rows(root) == []
    prepare(root, [])
    assert run(root, "run", "job.json")["loaded"] == 0


def check_bad_jobs(root):
    prepare(root, ["1,1,a\n"])
    bad = [make_job(extra=1), make_job(state="bad;state"), make_job(columns=dict(name={})),
           make_job(target=dict(type="sqlite", path="target.db", table="bad;table")),
           make_job(columns=dict(id=dict(type="integer", typo=True)))]
    for job in bad:
        (root / "job.json").write_text(json.dumps(job))
        run(root, "run", "job.json", code=2)
        assert not (root / "state").exists()


def peek_rows(root):
    peek = root / "peek"
    shutil.rmtree(peek, ignore_errors=True)
    peek.mkdir()
    for path in root.glob("target.db*"):
        shutil.copy(path, peek / path.name)
    return rows(peek)


def kill_and_resume(root, syscall, occurrence):
    prepare(root, source_lines())
    trace = root / "trace"
    prefix = ["strace", "-f", "-qq", "-o", trace, "-e", f"trace={syscall}",
              "-e", f"inject={syscall}:signal=SIGKILL:when={occurrence}"]
    result = run(root, "run", "job.json", code=None, prefix=prefix)
    if result.returncode == 0:
        return False
    assert result.returncode in (-9, 137), (syscall, occurrence, result.returncode, result.stderr)
    loaded = peek_rows(root)
    assert loaded == expected_rows()[:len(loaded)], (syscall, occurrence)
    assert run(root, "run", "job.json")["loaded"] == ROWS, (syscall, occurrence)
    assert rows(root) == expected_rows(), (syscall, occurrence)
    return True


def kill_every_call(root, syscall):
    occurrence = 1
    while kill_and_resume(root, syscall, occurrence):
        occurrence += 1
        assert occurrence < 500, syscall
    return occurrence - 1


def check_kills(root):
    if not shutil.which("strace"):
        raise SystemExit("strace is required for the kill checks")
    kills = {syscall: kill_every_call(root, syscall) for syscall in SYSCALLS}
    assert sum(kills.values()) > 10, kills
    return kills


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_complete_run(root)
        check_refusals(root)
        check_later_part(root)
        check_rejects_and_order(root)
        check_bad_jobs(root)
        kills = check_kills(root)
    print(f"PASS: unified SQLite jobs, refusals and resume after kills {kills}")


if __name__ == "__main__":
    main()
