"""One job file that loads related PostgreSQL tables in file order."""
import json

from connector_test import private_cluster


def stream(path):
    return dict(source=dict(format="jsonl", path=path),
                columns=dict(id=dict(type="integer"), value=dict(type="integer")))


def write_job(fixture, state, tables):
    streams = {table: stream(f"{table}.jsonl") for table in tables}
    job = dict(version=3, target=dict(type="postgres"), state=state, streams=streams)
    (fixture.root / f"{state}.json").write_text(json.dumps(job))


def count(fixture, table):
    return fixture.sql(f"SELECT count(*) FROM {table}")


def main():
    with private_cluster() as database:
        database.sql("CREATE TABLE parents(id bigint PRIMARY KEY, value integer);"
                     "CREATE TABLE children(id bigint PRIMARY KEY, "
                     "value integer REFERENCES parents(id))")
        (database.root / "parents.jsonl").write_text('{"id":1,"value":0}\n')
        (database.root / "children.jsonl").write_text('{"id":5,"value":1}\n')
        write_job(database, "wrong_order", ["children", "parents"])
        database.run("run", "wrong_order.json", code=1)
        assert count(database, "children") == "0" and count(database, "parents") == "0"
        write_job(database, "right_order", ["parents", "children"])
        summary = database.run("run", "right_order.json")
        assert [item["table"] for item in summary["streams"]] == ["parents", "children"]
        assert count(database, "parents") == "1" and count(database, "children") == "1"
        assert database.run("run", "right_order.json") == summary
    print("PASS: related PostgreSQL tables load in file order and replay")


if __name__ == "__main__":
    main()
