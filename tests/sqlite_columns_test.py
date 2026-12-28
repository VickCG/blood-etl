"""Loading into SQLite table columns, verified with Python's sqlite3 module."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()

SCHEMA = """CREATE TABLE stores(
    id INTEGER PRIMARY KEY, name TEXT, visits BIGINT, price REAL, active BOOLEAN,
    note TEXT DEFAULT 'kept')"""

FIRST = [
    dict(id=1, name="Hà Nội", visits=0, price=1.5, active=True),
    dict(id=2, name="", visits=None, price=3, active=False),
    dict(id=9007199254740993, name=None, visits=9223372036854775807, price=None, active=None),
]

REFUSED_VALUES = [
    ("name", 5), ("name", True), ("name", {"a": 1}),
    ("visits", "5"), ("visits", 1.5), ("visits", True), ("visits", 9223372036854775808),
    ("price", "1.5"), ("price", 9007199254740993), ("price", False),
    ("active", 1), ("active", "true"),
]


def run(root, *args, code=0):
    result = subprocess.run([BINARY, *args], cwd=root, capture_output=True, timeout=60)
    assert result.returncode == code, (args, result.returncode, result.stderr, result.stdout)
    if code:
        assert not result.stdout and b"secret" not in result.stderr, result
        return None
    return json.loads(result.stdout)


def write_rows(root, name, rows):
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (root / name).write_text(text, encoding="utf-8")


def query(root, statement):
    with closing(sqlite3.connect(root / "target.db")) as database:
        with database:
            return database.execute(statement).fetchall()


def snapshot(root):
    columns = "id, name, visits, price, active, note"
    types = "typeof(name), typeof(visits), typeof(price), typeof(active)"
    return query(root, f"SELECT {columns}, {types} FROM stores ORDER BY id")


def load(root, name, table="stores", code=0):
    return run(root, "sqlite-load-columns", name, "target.db", table, code=code)


def check_values_and_replay(root):
    write_rows(root, "first.jsonl", FIRST)
    assert load(root, "first.jsonl") == dict(rows=3, last_id=9007199254740993)
    assert snapshot(root) == [
        (1, "Hà Nội", 0, 1.5, 1, "kept", "text", "integer", "real", "integer"),
        (2, "", None, 3.0, 0, "kept", "text", "null", "real", "integer"),
        (9007199254740993, None, 9223372036854775807, None, None, "kept",
         "null", "integer", "null", "null"),
    ]
    query(root, "CREATE TABLE audit(id INTEGER)")
    query(root, "CREATE TRIGGER log AFTER UPDATE ON stores BEGIN INSERT INTO audit VALUES(new.id); END")
    load(root, "first.jsonl")
    assert query(root, "SELECT count(*) FROM audit") == [(0,)]


def check_partial_columns(root):
    write_rows(root, "rename.jsonl", [dict(id=1, name="HÀ NỘI")])
    query(root, "UPDATE stores SET note = 'edited' WHERE id = 1")
    query(root, "DELETE FROM audit")
    load(root, "rename.jsonl")
    assert snapshot(root)[0][:6] == (1, "HÀ NỘI", 0, 1.5, 1, "edited")
    assert query(root, "SELECT count(*) FROM audit") == [(1,)]


def check_refusals(root):
    before = snapshot(root)
    good = dict(id=1, name="secret", visits=1, price=1.0, active=True)
    for column, value in REFUSED_VALUES:
        write_rows(root, "bad.jsonl", [good, dict(good, id=2, **{column: value})])
        load(root, "bad.jsonl", code=1)
        assert snapshot(root) == before, (column, value)
    for rows in ([good, dict(id=2, name="x")], [dict(id=1, missing="secret")],
                 [dict(id=1, Name="x")]):
        write_rows(root, "bad.jsonl", rows)
        load(root, "bad.jsonl", code=1)
        assert snapshot(root) == before, rows
    (root / "bad.jsonl").write_text('{"id":1,"name":"a","name":"secret"}\n')
    load(root, "bad.jsonl", code=1)
    assert snapshot(root) == before


def check_constraints_and_targets(root):
    query(root, "CREATE TABLE strict_names(id INTEGER PRIMARY KEY, name TEXT NOT NULL ON CONFLICT IGNORE)")
    write_rows(root, "null.jsonl", [dict(id=1, name="x"), dict(id=2, name=None)])
    load(root, "null.jsonl", "strict_names", code=1)
    assert query(root, "SELECT count(*) FROM strict_names") == [(0,)]
    query(root, "DROP TABLE strict_names")
    query(root, "CREATE TABLE required_names(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    load(root, "null.jsonl", "required_names", code=1)
    assert query(root, "SELECT count(*) FROM required_names") == [(0,)]
    query(root, "CREATE TABLE keyless(id INTEGER, name TEXT)")
    query(root, "CREATE TABLE loose(id INTEGER PRIMARY KEY, name NUMERIC)")
    write_rows(root, "one.jsonl", [dict(id=1, name="x")])
    for table in ("keyless", "loose", "absent"):
        load(root, "one.jsonl", table, code=1)
    run(root, "sqlite-load-columns", "one.jsonl", "absent.db", "stores", code=1)
    assert not (root / "absent.db").exists()


def check_usage(root):
    run(root, "sqlite-load-columns", "one.jsonl", "target.db", code=2)
    run(root, "sqlite-load-columns", "one.jsonl", "target.db", "stores", "extra", code=2)
    load(root, "one.jsonl", "bad;name", code=2)
    run(root, "sqlite-load", "one.jsonl", "target.db", "stores", code=2)


def check_empty_and_keys_only(root):
    before = snapshot(root)
    (root / "empty.jsonl").touch()
    assert load(root, "empty.jsonl") == dict(rows=0, last_id=0)
    write_rows(root, "keys.jsonl", [dict(id=1), dict(id=50)])
    load(root, "keys.jsonl")
    after = snapshot(root)
    assert [row for row in after if row[0] != 50] == before
    assert next(row for row in after if row[0] == 50)[1] is None


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        query(root, SCHEMA)
        check_values_and_replay(root)
        check_partial_columns(root)
        check_refusals(root)
        check_constraints_and_targets(root)
        check_usage(root)
        check_empty_and_keys_only(root)
    print("PASS: SQLite column loads, replay, type refusals and rollback")


if __name__ == "__main__":
    main()
