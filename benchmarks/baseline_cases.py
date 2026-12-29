"""Workloads of the baseline benchmark: input, Blood plan, DuckDB query and expected records."""
from decimal import Decimal
import json
from pathlib import Path
import random
import sys

from suite_benchmark import CSV_ROW_BYTES, FIELDS, make_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import wide_data  # noqa: E402

WIDE_ROW_BYTES = 760
JSONL_ROW_BYTES = dict(plain=4140, escaped=4550)
FILTER_FIELDS = ("id", "name", "amount", "city", "note")
FILTER_ROW_BYTES = 200
BOM_FREE_NULL = "\\x01"


def column(field, trim=False):
    return dict(field=field, alias=field, trim=trim, required=True)


def rule(kind="string", casing="keep", equals=None):
    return dict(kind=kind, casing=casing, fallback=None, equals=equals)


def plan_for(paths, columns, rules=None, header=False):
    source, out, source_format = paths
    plan = dict(version=1 if rules is None else 2, input=str(source), directory=str(out),
                format=source_format, output="jsonl", columns=columns)
    if rules is None:
        return plan
    return dict(plan=plan, header=header, rules=rules)


def read_csv(source, names, header):
    types = ", ".join(f"'{name}': 'VARCHAR'" for name in names)
    return (f"read_csv('{source}', header={str(header).lower()}, auto_detect=false, delim=',', "
            f"quote='\"', escape='\"', nullstr='{BOM_FREE_NULL}', columns={{{types}}})")


class SuiteCase:
    """The full-output control and the mixed job of the workload suite."""

    source_format = "csv"
    row_bytes = CSV_ROW_BYTES

    def __init__(self, name):
        self.name = name

    def rows(self, count):
        rng = random.Random(count)
        for index in range(count):
            yield make_row(index, rng)

    def write(self, path, count):
        with path.open("w", encoding="utf-8", newline="") as stream:
            for values in self.rows(count):
                stream.write(",".join(values) + "\n")

    def plan(self, source, out):
        if self.name == "full":
            columns = [column(field) for field in FIELDS]
            return plan_for((source, out, "csv"), columns)
        kinds = dict(id=rule("integer"), amount=rule("decimal"), city=rule(casing="upper"),
                     status=rule(equals="active"))
        columns = [column(field, field == "name") for field in FIELDS]
        return plan_for((source, out, "csv"), columns, [kinds.get(f, rule()) for f in FIELDS])

    def select(self, source):
        table = read_csv(source, FIELDS, False)
        if self.name == "full":
            return f"SELECT * FROM {table}"
        casts = dict(id="CAST(id AS BIGINT) AS id", name="trim(name) AS name",
                     city="upper(city) AS city",
                     amount="CAST(amount AS DECIMAL(18,2)) AS amount")
        selected = ", ".join(casts.get(field, field) for field in FIELDS)
        return f"SELECT {selected} FROM {table} WHERE status = 'active'"

    def expected(self, count):
        return self.expect(self.rows(count))

    def expect(self, rows):
        for values in rows:
            record = dict(zip(FIELDS, values))
            if self.name == "full":
                yield record
                continue
            if record["status"] != "active":
                continue
            record.update(id=int(record["id"]), name=record["name"].strip(),
                          city=record["city"].upper(), amount=Decimal(record["amount"]))
            yield record


class FilterCase:
    """Keep one row in `step`, with the predicate before or after the columns that cost work."""

    source_format = "csv"
    row_bytes = FILTER_ROW_BYTES

    def __init__(self, step, position):
        self.name = f"filter-{step}-{position}"
        self.step = step
        names = list(FILTER_FIELDS)
        names.insert(0 if position == "first" else len(names), "flag")
        self.names = names

    def rows(self, count):
        rng = random.Random(count)
        note = "".join(rng.choices("abcdefghijklmnopqrstuvwxyz ", k=4096))
        for number in range(1, count + 1):
            start = rng.randrange(3900)
            yield dict(id=str(number), name="  Ada Lovelace  ", city="Lisbon",
                       amount=f"{rng.randrange(1, 99_999)}.{number % 100:02}",
                       note=note[start:start + 140], flag="1" if number % self.step == 0 else "0")

    def write(self, path, count):
        with path.open("w", encoding="utf-8", newline="") as stream:
            for row in self.rows(count):
                stream.write(",".join(row[name] for name in self.names) + "\n")

    def plan(self, source, out):
        kinds = dict(id=rule("integer"), name=rule(casing="upper"), amount=rule("decimal"),
                     city=rule(casing="upper"), note=rule(), flag=rule(equals="1"))
        columns = [column(name, name == "name") for name in self.names]
        return plan_for((source, out, "csv"), columns, [kinds[name] for name in self.names])

    def select(self, source):
        casts = dict(id="CAST(id AS BIGINT) AS id", name="upper(trim(name)) AS name",
                     city="upper(city) AS city",
                     amount="CAST(amount AS DECIMAL(18,2)) AS amount")
        selected = ", ".join(casts.get(name, name) for name in self.names)
        return f"SELECT {selected} FROM {read_csv(source, self.names, False)} WHERE flag = '1'"

    def expected(self, count):
        for row in self.rows(count):
            if row["flag"] != "1":
                continue
            row.update(id=int(row["id"]), name=row["name"].strip().upper(),
                       city=row["city"].upper(), amount=Decimal(row["amount"]))
            yield {name: row[name] for name in self.names}


class WideCase:
    """Three of 100 columns, with the flag in one of three positions."""

    source_format = "csv"
    row_bytes = WIDE_ROW_BYTES

    def __init__(self, position, quoting="plain"):
        self.name = f"wide-{position}-{quoting}"
        self.shape = wide_data.Case(step=1, flag_position=position, quoting=quoting)

    def write(self, path, count):
        wide_data.write_csv(path, self.shape._replace(rows=count))

    def plan(self, source, out):
        return wide_data.wide_plan(self.shape, source, out)

    def select(self, source):
        table = read_csv(source, wide_data.header(self.shape), True)
        selected = ", ".join(wide_data.SELECTED)
        return f"SELECT {selected} FROM {table} WHERE {wide_data.FLAG_FIELD} = '1'"

    def expected(self, count):
        return wide_data.expected_records(self.shape._replace(rows=count))


class JsonCase:
    """Two small fields beside a large unused string, with or without escapes."""

    source_format = "jsonl"

    def __init__(self, kind, placement):
        self.name = f"jsonl-{kind}-{placement}"
        self.kind = kind
        self.placement = placement
        self.row_bytes = JSONL_ROW_BYTES[kind]

    def write(self, path, count):
        if self.kind == "escaped":
            wide_data.write_jsonl(path, count, self.placement)
            return
        blob = "x" * wide_data.JSONL_BLOB_BYTES
        with path.open("w", encoding="utf-8") as stream:
            for number in range(1, count + 1):
                record = dict(wide_data.jsonl_record(number, self.placement), blob=blob)
                stream.write(json.dumps(record) + "\n")

    def plan(self, source, out):
        return plan_for((source, out, "jsonl"), [column("id"), column("value")])

    def select(self, source):
        return (f"SELECT id, value FROM read_json('{source}', format='newline_delimited', "
                "columns={'id': 'VARCHAR', 'value': 'VARCHAR'})")

    def expected(self, count):
        return wide_data.expected_jsonl(count)


def all_cases():
    cases = [SuiteCase("full"), SuiteCase("mixed")]
    cases += [FilterCase(step, position)
              for step in (1, 2, 100, 1000) for position in ("first", "last")]
    cases += [WideCase(position) for position in ("first", "middle", "last")]
    cases += [WideCase("middle", "embedded")]
    cases += [JsonCase(kind, placement)
              for kind in ("plain", "escaped") for placement in ("before", "after")]
    return {case.name: case for case in cases}
