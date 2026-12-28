"""Failed and interrupted exports must not leave pending files behind.

Linux only, no PostgreSQL server needed. Pass the release executable as argv[1].
"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()
ATTEMPTS = 3
STALE_NAME = ".pending-export-999999"
FAILING_PSQL = "#!/bin/sh\necho partial\nexit 1\n"


def run(root, arguments, code):
    env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}", PGHOST="unused",
               PGPORT="5432", PGDATABASE="unused", PGUSER="unused")
    result = subprocess.run([BINARY, *arguments], cwd=root, env=env, capture_output=True, timeout=60)
    assert result.returncode == code, (arguments, result.returncode, result.stderr)


def pending(root):
    return sorted(path.name for path in (root / "out").glob(".pending-export-*"))


def execute(root, statement):
    connection = sqlite3.connect(root / "data.db")
    with connection:
        connection.execute(statement)
    connection.close()


def prepare_database(root):
    execute(root, "CREATE TABLE etl_rows(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    execute(root, """INSERT INTO etl_rows VALUES(1, '{"id":1}')""")
    (root / "out").mkdir()


def check_repeated_failures(root, arguments):
    watermark = root / "out" / "watermark.json"
    for _ in range(ATTEMPTS):
        run(root, arguments, 1)
        assert pending(root) == [], pending(root)
    assert json.loads(watermark.read_text())["parts"] == 0


def check_sqlite_failure(root):
    prepare_database(root)
    execute(root, """UPDATE etl_rows SET payload = '{"id":2}'""")
    check_repeated_failures(root, ["sqlite-export", "data.db", "out"])


def check_client_failure(root):
    client = root / "psql"
    client.write_text(FAILING_PSQL)
    client.chmod(0o755)
    (root / "out").mkdir()
    check_repeated_failures(root, ["pg-export", "source", "out"])


def check_stale_files(root):
    prepare_database(root)
    arguments = ["sqlite-export", "data.db", "out"]
    run(root, arguments, 0)
    stale = root / "out" / STALE_NAME
    stale.write_text("partial")
    run(root, arguments, 0)
    assert pending(root) == [], "a run without new rows must remove leftovers"
    assert (root / "out" / "part-0.jsonl").read_text() == '{"id":1}\n'


def check_refused_directory(root):
    prepare_database(root)
    run(root, ["sqlite-export", "data.db", "out"], 0)
    (root / "out" / STALE_NAME).write_text("partial")
    (root / "data.db").rename(root / "old.db")
    execute(root, "CREATE TABLE etl_rows(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    run(root, ["sqlite-export", "data.db", "out"], 1)
    assert pending(root) == [STALE_NAME], "a refused directory must stay unchanged"


def main():
    failures = 0
    checks = (check_sqlite_failure, check_client_failure, check_stale_files, check_refused_directory)
    for check in checks:
        with tempfile.TemporaryDirectory() as directory:
            try:
                check(Path(directory))
                print("PASS", check.__name__)
            except AssertionError as error:
                failures += 1
                print("FAIL", check.__name__, error)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
