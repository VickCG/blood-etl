"""One job file from a source to a PostgreSQL table on a private cluster."""
import json
import shutil

from connector_test import private_cluster

ROWS = 2500
LABEL = "x" * 1000
COUNT = "SELECT count(*) FROM stores"


def make_job(state):
    return dict(version=3, source=dict(format="jsonl", path="stores.jsonl"),
                target=dict(type="postgres", table="stores"), state=state,
                columns=dict(id=dict(type="integer"), name=dict(trim=True),
                             visits=dict(type="integer")))


def write_source(fixture):
    lines = [json.dumps(dict(id=number, name=f" {LABEL} ", visits=None if number % 5 == 0 else 0))
             for number in range(1, ROWS + 1)]
    (fixture.root / "stores.jsonl").write_text("\n".join(lines) + "\n")


def check_contents(fixture):
    assert fixture.sql(COUNT) == str(ROWS)
    assert fixture.sql(f"{COUNT} WHERE name <> repeat('x', 1000)") == "0"
    assert fixture.sql(f"{COUNT} WHERE visits IS NULL") == str(ROWS // 5)
    assert fixture.sql(f"{COUNT} WHERE visits = 0") == str(ROWS - ROWS // 5)


def check_later_part(fixture):
    fixture.sql(f"ALTER TABLE stores ADD CONSTRAINT stop CHECK (id < {ROWS})")
    fixture.run("run", "job.json", code=1)
    loaded = int(fixture.sql(COUNT))
    assert 0 < loaded < ROWS and fixture.sql("SELECT max(id) FROM stores") == str(loaded)
    fixture.sql("ALTER TABLE stores DROP CONSTRAINT stop")
    assert fixture.run("run", "job.json")["loaded"] == ROWS
    check_contents(fixture)


def check_lost_checkpoint(fixture):
    state = fixture.root / "state"
    saved = (state / "load.json").read_bytes()
    shutil.copy(state / "load.json", fixture.root / "load.done")
    versions = fixture.sql("SELECT sum(xmin::text::bigint) FROM stores")
    (state / "load.json").unlink()
    fixture.run("run", "job.json", code=0)
    assert (state / "load.json").read_bytes() == saved
    assert fixture.sql("SELECT sum(xmin::text::bigint) FROM stores") == versions


def main():
    with private_cluster() as database:
        database.sql("CREATE TABLE stores(id bigint PRIMARY KEY, name text, visits integer)")
        write_source(database)
        (database.root / "job.json").write_text(json.dumps(make_job("state")))
        check_later_part(database)
        check_lost_checkpoint(database)
    print("PASS: unified PostgreSQL jobs, partial failure and replay")


if __name__ == "__main__":
    main()
