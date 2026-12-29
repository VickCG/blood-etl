"""The fast record paths and the general parsers must give the same rows and rejects.

The same logical rows are written so that the scanner can or cannot take its shortcut, including
records that cross the read buffer and records at the size limit. Linux. Pass the release
executable as argv[1].
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import wide_data

BINARY = Path(sys.argv[1]).resolve()
READ_BYTES = 262_144
MAX_RECORD_BYTES = 1_048_576
SENTINEL = "rejected-sentinel"
HEADER = ("skipped", "id", "middle", "name", "note", "tail")
NAMES = ["Ada", "  Hà Nội  ", "Zoë", "€5 ☂", "", " x", "𝔘𝔫𝔦 ", "plain name"]
SELECTED = ("id", "name", "note")


def logical_rows(count):
    for number in range(1, count + 1):
        row = dict(skipped="s" * (number % 7), id=str(number), middle="Nội" * (number % 5),
                   name=NAMES[number % len(NAMES)], note=f"n{number % 11}" * (number % 3),
                   tail="t" * (number % 40))
        if number % 13 == 0:
            row.update(id=f"{SENTINEL}-{number}")
        if number % 17 == 0:
            row.update(name=f"{SENTINEL}-{number}", note="")
        yield row


def expected_output(rows):
    records, rejects = [], []
    for position, row in enumerate(rows, 1):
        if not row["id"].isdigit():
            rejects.append(dict(row=position, code="E_CAST", column=1))
        elif not row["note"]:
            rejects.append(dict(row=position, code="E_REQUIRED", column=3))
        else:
            records.append(dict(id=wide_data.Number(row["id"]), name=row["name"].strip(" "),
                                note=row["note"]))
    return records, rejects


def plan_for(source_format):
    columns = [dict(field=f, alias=f, trim=f == "name", required=f != "name") for f in SELECTED]
    kinds = dict(id="integer", name="string", note="string")
    rules = [dict(kind=kinds[f], casing="keep", fallback=None, equals=None) for f in SELECTED]
    plan = dict(version=2, input="input", directory="out", format=source_format, output="jsonl",
                columns=columns)
    if source_format != "csv":
        return dict(plan=plan, header=False, rules=rules)
    return dict(plan=plan, header=True, rules=rules, source_columns=list(HEADER))


def quote(value):
    return '"' + value.replace('"', '""') + '"'


def csv_line(row, style, number):
    values = [row[name] for name in HEADER]
    if style == "escaped":
        values[0] = quote(values[0] + ' says "hi",\r\n')
    if style == "quoted" or (style == "mixed" and number % 2):
        values = [quote(v) if not v.startswith('"') else v for v in values]
    return ",".join(values)


def csv_source(rows, style, ending="\r\n", terminated=True):
    lines = [",".join(HEADER)] + [csv_line(row, style, n) for n, row in enumerate(rows, 1)]
    return (ending.join(lines) + (ending if terminated else "")).encode()


def jsonl_line(row, style):
    record = {name: row[name] for name in HEADER}
    if style == "nested":
        record["extra"] = [1, dict(a=None)]
    if style == "escaped":
        record["skipped"] += ' "quoted" \\ \n é'
    return json.dumps(record, ensure_ascii=style == "ascii", separators=(",", ":"))


def jsonl_source(rows, style, ending="\n", terminated=True):
    lines = [jsonl_line(row, style) for row in rows]
    return (ending.join(lines) + (ending if terminated else "")).encode()


def run(root, source_format, data, code=None):
    root.mkdir(parents=True)
    (root / "input").write_bytes(data)
    (root / "plan.json").write_text(json.dumps(plan_for(source_format)))
    out = root / "out"
    out.mkdir()
    done = subprocess.run([BINARY, "run", "plan.json"], cwd=root, capture_output=True, timeout=120)
    if code is not None:
        assert done.returncode == code, (done.returncode, done.stderr)
        return None
    assert done.returncode in (0, 3), (done.returncode, done.stderr)
    parts = json.loads(done.stdout)["parts"]
    output = b"".join((out / f"part-{i}.jsonl").read_bytes() for i in range(parts))
    rejects = b"".join((out / f"reject-{i}.jsonl").read_bytes() for i in range(parts))
    return output, [json.loads(line) for line in rejects.splitlines()]


def check_result(result, rows, label):
    output, rejects = result
    records, expected_rejects = expected_output(rows)
    assert wide_data.compare(output.splitlines(), records) == "match", label
    assert rejects == expected_rejects, (label, rejects[:3], expected_rejects[:3])
    assert SENTINEL.encode() not in output, (label, "a rejected row leaked into the output")


def check_styles(root):
    rows = list(logical_rows(3000))
    outputs = set()
    for style in ("plain", "quoted", "mixed", "escaped"):
        for number, (ending, terminated) in enumerate((("\r\n", True), ("\n", False))):
            label = (style, number)
            data = csv_source(rows, style, ending, terminated)
            result = run(root / f"csv-{style}-{number}", "csv", data)
            check_result(result, rows, label)
            outputs.add(result[0])
    for style in ("plain", "ascii", "nested", "escaped"):
        for number, (ending, terminated) in enumerate((("\r\n", True), ("\n", False))):
            data = jsonl_source(rows, style, ending, terminated)
            result = run(root / f"jsonl-{style}-{number}", "jsonl", data)
            check_result(result, rows, (style, number))
    assert len(outputs) == 1, "CSV paths gave different bytes"


def check_read_boundary(root):
    rows = list(logical_rows(40))
    rows[1].update(id="2", name="Hà Nội ☂", note="n2")
    for shift in range(-12, 13, 2):
        first = dict(rows[0], tail="x")
        base = len(csv_source([first], "plain"))
        first["tail"] = "x" * (READ_BYTES - base + shift + 1)
        placed = [first] + rows[1:]
        for style in ("plain", "quoted"):
            data = csv_source(placed, style)
            assert len(data) > READ_BYTES
            result = run(root / f"{style}{shift}", "csv", data)
            check_result(result, placed, (style, shift))
    for shift in range(-12, 13, 3):
        first = dict(rows[0], tail="x")
        base = len(jsonl_source([first], "plain"))
        first["tail"] = "x" * (READ_BYTES - base + shift + 1)
        placed = [first] + rows[1:]
        check_result(run(root / f"json{shift}", "jsonl", jsonl_source(placed, "plain")),
                     placed, ("jsonl", shift))


def sized_row(length, style):
    row = dict(skipped="", id="1", middle="", name="n", note="n", tail="")
    overhead = len(csv_line(row, style, 1).encode())
    return dict(row, tail="x" * (length - overhead))


def check_record_limit(root):
    for style in ("plain", "quoted"):
        for ending, carried in (("\n", 0), ("\r\n", 1)):
            for length, code in ((MAX_RECORD_BYTES - 1, None), (MAX_RECORD_BYTES, None),
                                 (MAX_RECORD_BYTES + 1, 1)):
                row = sized_row(length - carried, style)
                data = csv_source([row], style, ending)
                directory = root / f"{style}-{length}-{carried}"
                result = run(directory, "csv", data, code)
                if code is None:
                    check_result(result, [row], (style, length, carried))
                else:
                    assert [p for p in (directory / "out").iterdir()
                            if p.name.startswith("part-")] == []
    for length, code in ((MAX_RECORD_BYTES, None), (MAX_RECORD_BYTES + 1, 1)):
        row = sized_row(length, "plain")
        data = csv_source([row], "plain", "\n", False)
        result = run(root / f"tail-{length}", "csv", data, code)
        if code is None:
            check_result(result, [row], ("unterminated", length))


def main():
    with tempfile.TemporaryDirectory() as directory:
        for check in (check_styles, check_read_boundary, check_record_limit):
            check(Path(directory) / check.__name__)
            print("ok", check.__name__, flush=True)
    print("PASS: fast and general record paths agree on rows, rejects and limits")


if __name__ == "__main__":
    main()
