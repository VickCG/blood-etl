"""Integration tests with a private PostgreSQL cluster and synthetic data only."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

BINARY = Path(sys.argv[1]).resolve()


@contextmanager
def private_cluster():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        env = {"PATH": os.environ["PATH"], "HOME": directory, "PGUSER": "etl_test",
               "PGHOST": directory, "PGDATABASE": "postgres", "PGPORT": "5432",
               "LC_ALL": "C.UTF-8", "PGCLIENTENCODING": "UTF8"}
        if "LD_LIBRARY_PATH" in os.environ:
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        subprocess.run(["initdb", "-D", "db", "-U", env["PGUSER"], "-E", "UTF8",
                        "--no-locale", "--auth-local=trust", "--auth-host=reject"],
                       cwd=root, env=env, stdout=subprocess.DEVNULL, check=True)
        control = ["pg_ctl", "-D", "db", "-w"]
        options = f"-k {directory} -c listen_addresses=''"
        subprocess.run(control + ["-l", "server.log", "-o", options, "start"],
                       cwd=root, env=env, check=True)
        try:
            yield Fixture(root, env)
        finally:
            subprocess.run(control + ["-m", "fast", "stop"], cwd=root, env=env, check=True)


class Fixture:
    def __init__(self, root, env):
        self.root = root
        self.env = env

    def sql(self, statement):
        return subprocess.check_output(["psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-c", statement],
                                       env=self.env, cwd=self.root, text=True).strip()

    def run(self, *args, code=0):
        result = subprocess.run([BINARY, *args], cwd=self.root, env=self.env,
                                capture_output=True, timeout=60)
        assert result.returncode == code, (args, result.stderr, result.stdout)
        if code:
            assert not result.stdout and b"secret" not in result.stderr
            return None
        return json.loads(result.stdout)

    def rows(self, path):
        return [json.loads(line) for line in (self.root / path).read_text().splitlines()]


def check_postgres(fixture):
    snapshot = fixture.root / "snapshot"
    snapshot.mkdir()
    fixture.sql("CREATE TABLE source(id bigint PRIMARY KEY, name text);"
                "INSERT INTO source VALUES (1, 'Hà Nội'), (3, NULL);"
                "CREATE TABLE target(id bigint PRIMARY KEY, payload jsonb NOT NULL)")
    first = fixture.run("pg-export", "source", "snapshot")
    assert first["rows"] == 2 and first["last_id"] == 3
    assert fixture.run("pg-export", "source", "snapshot") == first
    fixture.sql("INSERT INTO source VALUES(5, 'new')")
    (snapshot / "part-1.jsonl").write_text("orphan")
    second = fixture.run("pg-export", "source", "snapshot")
    assert second["rows"] == 3 and second["parts"] == 2
    assert fixture.rows("snapshot/part-1.jsonl") == [dict(id=5, name="new")]
    fixture.run("pg-export", "target", "snapshot", code=1)
    fixture.run("pg-export", "source;bad", "snapshot", code=2)
    fixture.run("pg-load", "snapshot/part-0.jsonl", "target")
    fixture.run("pg-load", "snapshot/part-0.jsonl", "target")
    assert fixture.sql("SELECT count(*) FROM target") == "2"
    assert fixture.sql("SELECT payload->>'name' FROM target WHERE id=1") == "Hà Nội"
    (fixture.root / "updated").write_text('{"id":1,"name":"changed"}\n')
    fixture.run("pg-load", "updated", "target")
    assert fixture.sql("SELECT payload->>'name' FROM target WHERE id=1") == "changed"
    fixture.run("pg-load", "snapshot/part-0.jsonl", "target")
    fixture.sql("ALTER TABLE target ADD CHECK (id < 5)")
    (fixture.root / "blocked").write_text('{"id":1,"name":"secret"}\n{"id":5}\n')
    fixture.run("pg-load", "blocked", "target", code=1)
    assert fixture.sql("SELECT payload->>'name' FROM target WHERE id=1") == "Hà Nội"
    part = snapshot / "part-1.jsonl"
    original = part.read_bytes()
    part.write_bytes(original.replace(b"new", b"bad"))
    fixture.run("pg-export", "source", "snapshot", code=1)
    part.write_bytes(original)
    second["last_id"] += 1
    (snapshot / "watermark.json").write_text(json.dumps(second))
    fixture.run("pg-export", "source", "snapshot", code=1)


def check_sqlite(fixture):
    source = "snapshot/part-0.jsonl"
    fixture.run("sqlite-load", source, "local.db")
    fixture.run("sqlite-load", source, "local.db")
    (fixture.root / "local").mkdir()
    first = fixture.run("sqlite-export", "local.db", "local")
    assert fixture.rows("local/part-0.jsonl") == fixture.rows(source)
    assert first == fixture.run("sqlite-export", "local.db", "local")
    fixture.run("sqlite-load", "snapshot/part-1.jsonl", "local.db")
    assert fixture.run("sqlite-export", "local.db", "local")["last_id"] == 5
    (fixture.root / "broken").write_text('{"id":1}\n{"id":1}\n')
    fixture.run("sqlite-load", "broken", "local.db", code=1)
    with sqlite3.connect(fixture.root / "local.db") as connection:
        assert connection.execute("SELECT count(*) FROM etl_rows").fetchone() == (3,)


def check_retries(fixture):
    client = fixture.root / "psql"
    client.write_text("#!/bin/sh\necho retry >> attempts\nexit 2\n")
    client.chmod(0o700)
    previous = fixture.env["PATH"]
    fixture.env["PATH"] = f"{fixture.root}:{previous}"
    (fixture.root / "retry").mkdir()
    try:
        fixture.run("pg-export", "source", "retry", code=1)
        assert (fixture.root / "attempts").read_text().count("retry") == 4
        assert json.loads((fixture.root / "retry/watermark.json").read_text())["parts"] == 0
    finally:
        fixture.env["PATH"] = previous


def wait_for_client(marker):
    deadline = time.monotonic() + 10
    while not marker.exists():
        if time.monotonic() > deadline:
            raise TimeoutError("export never started")
        time.sleep(0.01)


def check_interruption(fixture):
    directory = fixture.root / "interrupt"
    directory.mkdir()
    fixture.run("pg-export", "source", "interrupt")
    original = (directory / "watermark.json").read_bytes()
    fixture.sql("INSERT INTO source VALUES (7, 'later')")
    client = fixture.root / "psql"
    client.write_text("#!/bin/sh\necho partial\ntouch started\nexec sleep 2\n")
    previous = fixture.env["PATH"]
    fixture.env["PATH"] = f"{fixture.root}:{previous}"
    try:
        command = [BINARY, "pg-export", "source", "interrupt"]
        with subprocess.Popen(command, env=fixture.env, cwd=fixture.root) as child:
            try:
                wait_for_client(fixture.root / "started")
            finally:
                child.kill()
                child.wait()
        assert child.returncode == -9
        assert (directory / "watermark.json").read_bytes() == original
    finally:
        fixture.env["PATH"] = previous
    assert fixture.run("pg-export", "source", "interrupt")["last_id"] == 7
    assert fixture.rows("interrupt/part-1.jsonl") == [dict(id=7, name="later")]


def check_lost_output(fixture):
    fixture.sql("CREATE TABLE lossy(id bigint PRIMARY KEY, name text);"
                "INSERT INTO lossy SELECT id, repeat('é', 100) FROM generate_series(1,5) AS id")
    previous = fixture.env["PATH"]
    real = shutil.which("psql", path=previous)
    client = fixture.root / "psql"
    for name, damage in (("lost-row", "2d"), ("lost-bytes", "2s/é//")):
        directory = fixture.root / name
        directory.mkdir()
        client.write_text(f'#!/bin/sh\n"{real}" "$@" > raw || exit\nsed \'{damage}\' raw\n')
        client.chmod(0o700)
        fixture.env["PATH"] = f"{fixture.root}:{previous}"
        try:
            fixture.run("pg-export", "lossy", name, code=1)
        finally:
            fixture.env["PATH"] = previous
        assert [path.name for path in directory.iterdir()] == ["watermark.json"]
        assert fixture.run("pg-export", "lossy", name)["rows"] == 5
        assert sorted(path.name for path in directory.iterdir()) == ["part-0.jsonl", "watermark.json"]


def benchmark(fixture):
    fixture.sql("CREATE TABLE bench AS SELECT id, repeat('x', 80) AS label "
                "FROM generate_series(1,100000) AS id;"
                "CREATE TABLE imported(id bigint PRIMARY KEY, payload jsonb NOT NULL)")
    (fixture.root / "bench").mkdir()
    start = time.monotonic()
    assert fixture.run("pg-export", "bench", "bench")["rows"] == 100000
    middle = time.monotonic()
    assert fixture.run("pg-load", "bench/part-0.jsonl", "imported")["rows"] == 100000
    end = time.monotonic()
    assert fixture.sql("SELECT count(*) FROM imported JOIN bench USING(id) "
                       "WHERE payload = to_jsonb(bench)") == "100000"
    print(f"100000 rows: export {middle-start:.3f}s, import {end-middle:.3f}s")


def check_empty_and_large_keys(fixture):
    source = fixture.root / "edge.jsonl"
    directory = fixture.root / "edge"
    directory.mkdir()
    source.touch()
    assert fixture.run("sqlite-load", "edge.jsonl", "edge.db")["rows"] == 0
    assert fixture.run("sqlite-export", "edge.db", "edge")["parts"] == 0
    value = dict(id=9007199254740993, label='a,b\t☂ "quoted"\n', enabled=False)
    source.write_text(json.dumps(value, ensure_ascii=False) + "\n")
    fixture.run("sqlite-load", "edge.jsonl", "edge.db")
    assert fixture.run("sqlite-export", "edge.db", "edge")["last_id"] == value["id"]
    assert fixture.rows("edge/part-0.jsonl") == [value]
    fixture.run("pg-load", "edge.jsonl", "target_edge")
    assert json.loads(fixture.sql("SELECT payload FROM target_edge")) == value


def check_pipeline(fixture):
    directory = fixture.root / "transformed"
    directory.mkdir()
    plan = dict(version=2, input="snapshot/part-0.jsonl", directory="transformed",
                format="jsonl", output="jsonl", columns=[
                    dict(field="id", alias="id", trim=False, required=True),
                    dict(field="name", alias="city", trim=True, required=False)])
    rules = [dict(kind="integer", casing="keep", fallback=None, equals=None),
             dict(kind="string", casing="upper", fallback=None, equals=None)]
    config = dict(plan=plan, rules=rules, header=False)
    (fixture.root / "config.json").write_text(json.dumps(config))
    fixture.run("validate", "config.json")
    assert fixture.run("run", "config.json")["complete"]
    assert fixture.rows("transformed/part-0.jsonl") == [
        dict(id=1, city="HÀ NỘI"), dict(id=3, city=None)]


def check_parquet(fixture):
    import pyarrow.parquet as parquet

    (fixture.root / "columnar").mkdir()
    source = "transformed/part-0.jsonl"
    fixture.run("parquet", source, "columnar")
    fixture.run("parquet", source, "columnar", code=1)
    records = parquet.read_table(fixture.root / "columnar/rows.parquet").to_pylist()
    assert [record["id"] for record in records] == [1, 3]
    assert [json.loads(record["payload"]) for record in records] == fixture.rows(source)


def main():
    with private_cluster() as database:
        check_postgres(database)
        check_sqlite(database)
        check_retries(database)
        check_interruption(database)
        check_lost_output(database)
        database.sql("CREATE TABLE target_edge(id bigint PRIMARY KEY, payload jsonb NOT NULL)")
        check_empty_and_large_keys(database)
        check_pipeline(database)
        benchmark(database)
        check_parquet(database)
        print("PASS: PostgreSQL, SQLite, retries, rollback, incremental exports and Parquet")


if __name__ == "__main__":
    main()
