"""Loading into PostgreSQL table columns on a private cluster with synthetic data."""
import json

from connector_test import private_cluster

SCHEMA = """CREATE TABLE stores(
    id bigint PRIMARY KEY, name text, visits integer, price numeric(10,2), ratio double precision,
    active boolean, code varchar(3), tags jsonb, seen timestamptz, note text DEFAULT 'kept')"""

FIRST = [
    dict(id=1, name="Hà Nội", visits=0, price=1.5, ratio=0.1, active=True, code="abc",
         tags={"a": [1, None]}, seen="2026-12-28T10:00:00+00:00"),
    dict(id=2, name="", visits=None, price=3, ratio=2, active=False, code="",
         tags=[], seen=None),
    dict(id=9007199254740993, name=None, visits=-2147483648, price=None, ratio=None,
         active=None, code=None, tags=None, seen=None),
]

REFUSED_VALUES = [
    ("name", 5), ("name", {"a": 1}),
    ("visits", "5"), ("visits", 1.5), ("visits", 2147483648), ("visits", True),
    ("price", 1.234), ("price", "1.50"), ("price", 100000000),
    ("ratio", 9007199254740993),
    ("active", 1), ("active", "true"),
    ("code", "abcd"), ("code", "abc "),
    ("seen", "now"), ("seen", "2026-12-28T10:00:00.1234567+00:00"), ("seen", "2026-12-28"),
]


def write_rows(fixture, name, rows):
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (fixture.root / name).write_text(text, encoding="utf-8")


def snapshot(fixture):
    return fixture.sql("SELECT coalesce(jsonb_agg(to_jsonb(stores) ORDER BY id), '[]') FROM stores")


def stored(fixture):
    return json.loads(snapshot(fixture))


def load(fixture, name, table="stores", code=0):
    return fixture.run("pg-load-columns", name, table, code=code)


def check_values_and_replay(fixture):
    write_rows(fixture, "first.jsonl", FIRST)
    assert load(fixture, "first.jsonl") == dict(rows=3, last_id=9007199254740993)
    assert stored(fixture) == [dict(row, note="kept") for row in FIRST]
    versions = fixture.sql("SELECT string_agg(xmin::text, ',' ORDER BY id) FROM stores")
    load(fixture, "first.jsonl")
    assert fixture.sql("SELECT string_agg(xmin::text, ',' ORDER BY id) FROM stores") == versions


def check_partial_columns(fixture):
    write_rows(fixture, "rename.jsonl", [dict(id=1, name="HÀ NỘI")])
    fixture.sql("UPDATE stores SET note = 'edited' WHERE id = 1")
    load(fixture, "rename.jsonl")
    assert stored(fixture)[0] == dict(FIRST[0], name="HÀ NỘI", note="edited")


def check_refusals(fixture):
    before = snapshot(fixture)
    good = dict(FIRST[0], name="secret")
    for column, value in REFUSED_VALUES:
        write_rows(fixture, "bad.jsonl", [good, dict(good, id=2, **{column: value})])
        load(fixture, "bad.jsonl", code=1)
        assert snapshot(fixture) == before, (column, value)
    for rows in ([good, dict(id=2, name="x")], [dict(id=1, missing="secret")],
                 [dict(id=1, Name="x")]):
        write_rows(fixture, "bad.jsonl", rows)
        load(fixture, "bad.jsonl", code=1)
        assert snapshot(fixture) == before, rows
    (fixture.root / "bad.jsonl").write_text('{"id":1,"name":"a","name":"secret"}\n')
    load(fixture, "bad.jsonl", code=1)
    assert snapshot(fixture) == before


def check_targets(fixture):
    write_rows(fixture, "one.jsonl", [dict(id=1, name="x")])
    fixture.sql("CREATE TABLE keyless(id bigint, name text)")
    load(fixture, "one.jsonl", "keyless", code=1)
    load(fixture, "one.jsonl", "absent", code=1)
    load(fixture, "one.jsonl", "bad;name", code=2)
    assert fixture.sql("SELECT count(*) FROM keyless") == "0"
    before = snapshot(fixture)
    (fixture.root / "empty.jsonl").touch()
    assert load(fixture, "empty.jsonl") == dict(rows=0, last_id=0)
    write_rows(fixture, "keys.jsonl", [dict(id=1), dict(id=2)])
    load(fixture, "keys.jsonl")
    assert snapshot(fixture) == before


def check_export_round_trip(fixture):
    fixture.sql("CREATE TABLE copied (LIKE stores INCLUDING ALL)")
    (fixture.root / "exported").mkdir()
    fixture.run("pg-export", "stores", "exported")
    load(fixture, "exported/part-0.jsonl", "copied")
    differences = fixture.sql("(TABLE stores EXCEPT TABLE copied) UNION ALL "
                              "(TABLE copied EXCEPT TABLE stores)")
    assert differences == ""


def main():
    with private_cluster() as database:
        database.env["PGTZ"] = "UTC"
        database.sql(SCHEMA)
        check_values_and_replay(database)
        check_partial_columns(database)
        check_refusals(database)
        check_targets(database)
        check_export_round_trip(database)
    print("PASS: PostgreSQL column loads, replay, type refusals and rollback")


if __name__ == "__main__":
    main()
