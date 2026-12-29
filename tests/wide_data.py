"""Deterministic wide CSV and JSONL fixtures with expected results independent of the ETL code.

Rows are generated and checked one at a time. The same case always gives the same bytes, so every
engine under comparison reads identical input.
"""
import csv
import io
import itertools
import json
import random
from typing import NamedTuple

FIELDS = tuple(f"c{index:03}" for index in range(100))
ID_FIELD = "c000"
FLAG_FIELD = "c050"
NUMBER_FIELD = "c099"
SELECTED = (ID_FIELD, FLAG_FIELD, NUMBER_FIELD)
SEED = 20261229
STEPS = {1: 10_000, 2: 5_000, 100: 100, 1000: 10}
JSONL_BLOB_BYTES = 4096
WORDS = ("store", "street", "cafe", "résumé", "€5", "☂", "north", "x", "")


class Case(NamedTuple):
    step: int = 1
    rows: int = 10_000
    flag_position: str = "middle"
    quoting: str = "plain"


def header(case):
    names = [name for name in FIELDS if name != FLAG_FIELD]
    position = dict(first=0, middle=FIELDS.index(FLAG_FIELD), last=len(names))[case.flag_position]
    names.insert(position, FLAG_FIELD)
    return tuple(names)


def unused_value(rng, quoting):
    value = " ".join(rng.choices(WORDS, k=rng.randrange(0, 3)))
    if quoting == "embedded" and rng.randrange(20) == 0:
        return f'{value}, said "stop"\r\nthen left'
    return value


def source_rows(case):
    rng = random.Random(SEED)
    for number in range(1, case.rows + 1):
        row = {name: unused_value(rng, case.quoting) for name in FIELDS}
        row[ID_FIELD] = str(number)
        row[FLAG_FIELD] = "1" if number % case.step == 0 else "0"
        row[NUMBER_FIELD] = f"{rng.randrange(-10**9, 10**9)}.{number % 100:02}"
        yield row


def csv_line(values, quoting):
    buffer = io.StringIO()
    style = csv.QUOTE_ALL if quoting == "quoted" else csv.QUOTE_MINIMAL
    csv.writer(buffer, quoting=style, lineterminator="\r\n").writerow(values)
    return buffer.getvalue().encode()


def write_csv(path, case):
    names = header(case)
    with path.open("wb") as stream:
        stream.write((",".join(names) + "\r\n").encode())
        for row in source_rows(case):
            stream.write(csv_line([row[name] for name in names], case.quoting))


def expected_records(case):
    for row in source_rows(case):
        if row[FLAG_FIELD] == "1":
            yield {name: row[name] for name in SELECTED}


def wide_plan(case, source, out):
    columns = [dict(field=name, alias=name, trim=False, required=True) for name in SELECTED]
    rules = [dict(kind="string", casing="keep", fallback=None,
                  equals="1" if name == FLAG_FIELD else None) for name in SELECTED]
    plan = dict(version=2, input=str(source), directory=str(out), format="csv", output="jsonl",
                columns=columns)
    return dict(plan=plan, header=True, rules=rules, source_columns=list(FIELDS))


def jsonl_record(number, placement):
    blob = ('a "quoted" back\\slash é ☂ \n\t' * JSONL_BLOB_BYTES)[:JSONL_BLOB_BYTES]
    selected = dict(id=str(number), value=f"v{number % 7}")
    if placement == "before":
        return dict(selected, blob=blob)
    return dict(dict(blob=blob), **selected)


def write_jsonl(path, rows, placement):
    with path.open("wb") as stream:
        for number in range(1, rows + 1):
            line = json.dumps(jsonl_record(number, placement), ensure_ascii=False)
            stream.write(line.encode() + b"\n")


def expected_jsonl(rows):
    for number in range(1, rows + 1):
        yield dict(id=str(number), value=f"v{number % 7}")


class Number(NamedTuple):
    digits: str


def read_record(line):
    return json.loads(line, parse_int=Number, parse_float=Number)


def compare(lines, expected):
    """Return "match" or the first difference in order, values, types or count."""
    pairs = itertools.zip_longest(lines, expected)
    for position, (line, wanted) in enumerate(pairs, 1):
        if line is None:
            return f"row {position} is missing"
        if wanted is None:
            return f"row {position} is extra"
        actual = read_record(line)
        if actual != wanted or list(actual) != list(wanted):
            return f"row {position} differs"
    return "match"


def output_lines(out, parts, extension="jsonl"):
    for index in range(parts):
        with (out / f"part-{index}.{extension}").open("rb") as stream:
            yield from stream


class Malformed(NamedTuple):
    name: str
    row: bytes
    code: str
    column: int


MALFORMED_HEADER = b"id,flag,amount\n"
MALFORMED = (
    Malformed("too few fields", b"1,1\n", "E_CSV", 0),
    Malformed("too many fields", b"2,1,5,extra\n", "E_CSV", 0),
    Malformed("text after a closing quote", b'3,"1"x,5\n', "E_CSV", 0),
    Malformed("quote inside a plain field", b'4,1"2",5\n', "E_CSV", 0),
    Malformed("fractional integer", b"5,1,5.5\n", "E_CAST", 3),
    Malformed("empty required value", b"6,,5\n", "E_REQUIRED", 2),
)
