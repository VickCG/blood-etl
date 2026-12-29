"""Schema inspection, the check before loading and reconciliation on a private cluster."""
import json
import subprocess

from connector_test import BINARY, private_cluster

ROWS = 5
SCHEMA = """CREATE DOMAIN money_amount AS numeric(12,2);
CREATE TABLE stores(id bigint PRIMARY KEY, name text NOT NULL, visits integer,
    price money_amount, active boolean, tags jsonb, note text NOT NULL DEFAULT 'kept')"""


def columns(**changes):
    wanted = dict(id=dict(type="integer"), name=dict(), visits=dict(type="integer"),
                  price=dict(type="decimal"), active=dict(type="boolean"), tags=dict())
    wanted.update(changes)
    return {name: options for name, options in wanted.items() if options is not None}


def write_job(fixture, name, table="stores", wanted=None):
    job = dict(version=3, source=dict(format="jsonl", path="stores.jsonl"),
               target=dict(type="postgres", table=table), state=f"state_{name}",
               columns=wanted or columns())
    (fixture.root / f"{name}.json").write_text(json.dumps(job))
    return f"{name}.json"


def write_source(fixture):
    lines = [json.dumps(dict(id=number, name=f"store {number}", visits=number, price="2.50",
                             active=True, tags="a")) for number in range(1, ROWS + 1)]
    (fixture.root / "stores.jsonl").write_text("\n".join(lines) + "\n")


def run(fixture, command, job, code):
    result = subprocess.run([BINARY, command, job], cwd=fixture.root, env=fixture.env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == code, (command, job, result.stderr, result.stdout)
    return result


def check_inspection(fixture):
    schema = fixture.run("pg-schema", "stores")
    by_name = {column["name"]: column for column in schema["columns"]}
    assert schema["exists"] and not schema["has_triggers"]
    assert by_name["id"]["unique"] and by_name["name"]["required"]
    assert not by_name["note"]["required"] and by_name["price"]["json_kind"] == "number"
    assert by_name["tags"]["json_kind"] == "json" and by_name["active"]["json_kind"] == "boolean"
    assert fixture.run("pg-schema", "absent")["exists"] is False
    fixture.run("pg-schema", "bad;name", code=2)


def check_mismatches(fixture):
    cases = [
        ("absent", "absent", columns(), "does not exist"),
        ("extra", "stores", columns(missing=dict()), "column=missing is not in the table"),
        ("text", "stores", columns(visits=dict()), "column=visits has type integer"),
        ("number", "stores", columns(name=dict(type="integer")), "column=name has type text"),
        ("omitted", "stores", columns(name=None), "column=name is required"),
    ]
    for name, table, wanted, message in cases:
        job = write_job(fixture, name, table, wanted)
        for command in ("check", "run"):
            result = run(fixture, command, job, 1)
            assert "E_SCHEMA" in result.stderr and message in result.stderr, (name, result.stderr)
        assert not (fixture.root / f"state_{name}" / "staged").exists(), name
    fixture.sql("CREATE TABLE loose(id bigint, name text)")
    job = write_job(fixture, "keyless", "loose", dict(id=dict(type="integer"), name=dict()))
    assert "primary key" in run(fixture, "check", job, 1).stderr


def check_triggers_fill_required_columns(fixture):
    fixture.sql("""CREATE TABLE audited(id bigint PRIMARY KEY, source text NOT NULL);
        CREATE FUNCTION fill() RETURNS trigger LANGUAGE plpgsql AS
        $$BEGIN NEW.source := 'etl'; RETURN NEW; END$$;
        CREATE TRIGGER fill BEFORE INSERT ON audited FOR EACH ROW EXECUTE FUNCTION fill()""")
    job = write_job(fixture, "audited", "audited", dict(id=dict(type="integer")))
    run(fixture, "check", job, 0)
    assert fixture.run("run", job)["loaded"] == ROWS


def check_reconciliation(fixture):
    job = write_job(fixture, "good")
    run(fixture, "check", job, 0)
    run(fixture, "verify", job, 1)
    assert fixture.run("run", job)["loaded"] == ROWS
    matched = dict(table="stores", rows=ROWS, missing=0, different=0, matched=True)
    assert fixture.run("verify", job) == matched
    assert fixture.run("check", job)["valid"]

    fixture.sql("INSERT INTO stores(id, name) VALUES (100, 'added by the application')")
    assert fixture.run("verify", job) == matched
    fixture.sql("DELETE FROM stores WHERE id = 2; UPDATE stores SET price = 9 WHERE id = 3")
    result = run(fixture, "verify", job, 1)
    assert json.loads(result.stdout) == dict(matched, missing=1, different=1, matched=False)
    assert fixture.sql("SELECT count(*) FROM stores WHERE id = 2") == "0"

    part = fixture.root / "state_good/staged/part-0.jsonl"
    original = part.read_bytes()
    part.write_bytes(original.replace(b"store 1", b"store 9"))
    assert "E_VERIFY" in run(fixture, "verify", job, 1).stderr
    part.write_bytes(original)
    changed = write_job(fixture, "good", wanted=columns(tags=None))
    assert "E_VERIFY" in run(fixture, "verify", changed, 1).stderr


def check_streams(fixture):
    stream = dict(source=dict(format="jsonl", path="stores.jsonl"),
                  columns=columns())
    job = dict(version=3, target=dict(type="postgres"), state="many",
               streams=dict(stores=stream))
    fixture.sql("TRUNCATE stores")
    (fixture.root / "many.json").write_text(json.dumps(job))
    run(fixture, "check", "many.json", 0)
    assert fixture.run("run", "many.json")["complete"]
    assert fixture.run("verify", "many.json")["matched"]


def main():
    with private_cluster() as database:
        database.sql(SCHEMA)
        write_source(database)
        check_inspection(database)
        check_mismatches(database)
        check_triggers_fill_required_columns(database)
        check_reconciliation(database)
        check_streams(database)
    print("PASS: schema inspection, mismatches before loading and reconciliation")


if __name__ == "__main__":
    main()
