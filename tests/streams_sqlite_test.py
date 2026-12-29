"""One job file that loads several SQLite tables."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()

YAML_JOB = """version: 3
target: {type: sqlite, path: target.db}
state: state
streams:
  stores:
    source: {format: csv, path: stores.csv, header: true}
    columns:
      id: {type: integer}
      name: {}
  products:
    source: {format: jsonl, path: products.jsonl}
    columns:
      id: {type: integer}
      title: {}
"""


def run(root, *args, code=0):
    result = subprocess.run([BINARY, *args], cwd=root, capture_output=True, timeout=60)
    assert result.returncode == code, (args, result.returncode, result.stderr, result.stdout)
    if code in (1, 2):
        assert not result.stdout, result
        return result.stderr.decode()
    return json.loads(result.stdout)


def query(root, statement):
    with closing(sqlite3.connect(root / "target.db")) as database:
        with database:
            return database.execute(statement).fetchall()


def contents(root):
    return (query(root, "SELECT id, name FROM stores ORDER BY id"),
            query(root, "SELECT id, title FROM products ORDER BY id"))


def stream(path, column, source_format="csv", **options):
    source = dict(format=source_format, path=path, header=source_format == "csv")
    return dict(source=source, columns=dict(id=dict(type="integer"), **{column: options}))


def make_job(**streams):
    return dict(version=3, target=dict(type="sqlite", path="target.db"), state="state", streams=streams)


def write_job(root, job):
    (root / "job.json").write_text(json.dumps(job))


def both():
    return make_job(stores=stream("stores.csv", "name"),
                    products=stream("products.jsonl", "title", "jsonl"))


def prepare(root):
    shutil.rmtree(root / "state", ignore_errors=True)
    (root / "target.db").unlink(missing_ok=True)
    query(root, "CREATE TABLE stores(id INTEGER PRIMARY KEY, name TEXT)")
    query(root, "CREATE TABLE products(id INTEGER PRIMARY KEY, title TEXT)")
    (root / "stores.csv").write_text("id,name\n1,a\n2,b\n")
    (root / "products.jsonl").write_text('{"id":7,"title":"x"}\n')
    write_job(root, both())


def check_order_and_replay(root):
    prepare(root)
    (root / "job.yaml").write_text(YAML_JOB)
    assert run(root, "validate", "job.yaml") == dict(valid=True)
    assert not (root / "state").exists()
    summary = run(root, "run", "job.yaml")
    assert summary["complete"] and [item["table"] for item in summary["streams"]] == ["stores", "products"]
    assert [item["loaded"] for item in summary["streams"]] == [2, 1]
    assert contents(root) == ([(1, "a"), (2, "b")], [(7, "x")])
    query(root, "UPDATE stores SET name = 'edited' WHERE id = 1")
    assert run(root, "run", "job.yaml") == summary
    assert contents(root)[0][0] == (1, "edited")


def check_failure_stops_and_resumes(root):
    prepare(root)
    job = both()
    job["streams"]["later"] = stream("stores.csv", "name")
    query(root, "CREATE TABLE later(id INTEGER PRIMARY KEY, name TEXT)")
    query(root, "CREATE TRIGGER stop BEFORE INSERT ON products BEGIN SELECT RAISE(ABORT, 'stop'); END")
    write_job(root, job)
    assert "E_STREAM: stopped at table products" in run(root, "run", "job.json", code=1)
    assert contents(root) == ([(1, "a"), (2, "b")], [])
    assert query(root, "SELECT count(*) FROM later") == [(0,)]
    query(root, "DROP TRIGGER stop")
    assert len(run(root, "run", "job.json")["streams"]) == 3
    assert contents(root)[1] == [(7, "x")]
    assert query(root, "SELECT count(*) FROM later") == [(2,)]


def check_rejects_and_added_stream(root):
    prepare(root)
    (root / "stores.csv").write_text("id,name\noops,a\n2,b\n")
    write_job(root, make_job(stores=stream("stores.csv", "name")))
    assert run(root, "run", "job.json", code=3)["streams"][0]["rejected"] == 1
    write_job(root, both())
    summary = run(root, "run", "job.json", code=3)
    assert [item["loaded"] for item in summary["streams"]] == [1, 1]
    changed = both()
    changed["streams"]["stores"] = stream("stores.csv", "name", trim=True)
    write_job(root, changed)
    assert "E_STREAM: stopped at table stores" in run(root, "run", "job.json", code=1)


def check_fixing_a_mistake(root):
    prepare(root)
    for wrong in (stream("absent.csv", "name"), stream("stores.csv", "title")):
        job = both()
        job["streams"]["stores"] = wrong
        write_job(root, job)
        run(root, "run", "job.json", code=1)
        assert contents(root) == ([], [])
        write_job(root, both())
        assert run(root, "run", "job.json")["complete"]
        prepare(root)


def check_bad_jobs(root):
    prepare(root)
    good = stream("stores.csv", "name")
    mixed = dict(make_job(stores=good), source=good["source"])
    named = make_job(stores=good)
    named["target"]["table"] = "stores"
    extra = make_job(stores=dict(good, extra=1))
    for job in (mixed, named, extra, make_job(), make_job(**{"bad;name": good})):
        write_job(root, job)
        run(root, "validate", "job.json", code=2)
        run(root, "run", "job.json", code=2)
        assert not (root / "state").exists()
    text = json.dumps(make_job(stores=good))
    (root / "job.json").write_text(text.replace('"stores": {', '"stores": {}, "stores": {', 1))
    run(root, "run", "job.json", code=2)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_order_and_replay(root)
        check_failure_stops_and_resumes(root)
        check_rejects_and_added_stream(root)
        check_fixing_a_mistake(root)
        check_bad_jobs(root)
    print("PASS: several SQLite tables from one job, stop on failure, resume and corrections")


if __name__ == "__main__":
    main()
