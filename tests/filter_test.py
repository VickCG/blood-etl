"""A filtered-out row is still validated, and every row is counted once across parts and restarts.

Linux with strace. Pass the release executable as argv[1].
"""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()
FIELDS = ("first", "count", "label", "score", "price", "flag")
KINDS = dict(first=("string", "keep", None, "yes"), count=("integer", "keep", None, "5"),
             label=("string", "upper", None, "X"), score=("float", "keep", "1.5", None),
             price=("decimal", "keep", None, None), flag=("boolean", "keep", None, None))
GOOD = dict(first="yes", count="5", label="x", score="2", price="1.50", flag="true")
EMITTED = '{"first":"yes","count":5,"label":"X","score":2.0,"price":1.50,"flag":true}'
CASES = [
    ({}, "emit"),
    (dict(first="no"), "skip"),
    (dict(count="6"), "skip"),
    (dict(label="y"), "skip"),
    (dict(first="no", label="y", count="6"), "skip"),
    (dict(first="no", count="oops"), ("E_CAST", 2)),
    (dict(first="no", count="9223372036854775808"), ("E_CAST", 2)),
    (dict(first="no", count=""), ("E_REQUIRED", 2)),
    (dict(first="no", score="fast"), ("E_CAST", 4)),
    (dict(first="no", score="1e999"), ("E_CAST", 4)),
    (dict(first="no", price="1e5"), ("E_CAST", 5)),
    (dict(first="no", flag="1"), ("E_CAST", 6)),
    (dict(count="6", flag="yes"), ("E_CAST", 6)),
    (dict(label="y", price="."), ("E_CAST", 5)),
    (dict(first="no", count="oops", price="1e5"), ("E_CAST", 2)),
    (dict(first="", count="oops"), ("E_REQUIRED", 1)),
]
PARTS_ROWS = 90_000
PADDING = "n" * 1500


def rules_for(fields, kinds):
    columns = [dict(field=f, alias=f, trim=True, required=f != "score") for f in fields]
    rules = [dict(kind=kinds[f][0], casing=kinds[f][1], fallback=kinds[f][2], equals=kinds[f][3])
             for f in fields]
    return columns, rules


def plan_for(source_format, columns, rules):
    plan = dict(version=2, input="input", directory="out", format=source_format, output="jsonl",
                columns=columns)
    return dict(plan=plan, header=False, rules=rules)


def csv_bytes(rows, quoting):
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=quoting, lineterminator="\n")
    writer.writerows([row[field] for field in FIELDS] for row in rows)
    return buffer.getvalue().encode()


def jsonl_bytes(rows, extra):
    return "".join(json.dumps(dict(row, **extra), separators=(",", ":")) + "\n"
                   for row in rows).encode()


def run(root, plan, data):
    (root / "plan.json").write_text(json.dumps(plan))
    (root / "input").write_bytes(data)
    out = root / "out"
    out.mkdir(parents=True)
    done = subprocess.run([BINARY, "run", "plan.json"], cwd=root, capture_output=True, timeout=120)
    assert done.returncode == 3, done.stderr
    return json.loads(done.stdout), out


def read_parts(out, prefix, parts):
    lines = []
    for index in range(parts):
        lines += (out / f"{prefix}-{index}.jsonl").read_text().splitlines()
    return lines


def expected_results():
    emitted = [EMITTED for _, outcome in CASES if outcome == "emit"]
    rejects = [dict(row=position, code=outcome[0], column=outcome[1])
               for position, (_, outcome) in enumerate(CASES, 1) if isinstance(outcome, tuple)]
    return emitted, rejects, sum(outcome == "skip" for _, outcome in CASES)


def check_first_error_wins(root):
    rows = [dict(GOOD, **changes) for changes, _ in CASES]
    columns, rules = rules_for(FIELDS, KINDS)
    inputs = dict(plain=("csv", csv_bytes(rows, csv.QUOTE_MINIMAL)),
                  quoted=("csv", csv_bytes(rows, csv.QUOTE_ALL)),
                  flat=("jsonl", jsonl_bytes(rows, {})),
                  parsed=("jsonl", jsonl_bytes(rows, dict(unused=[1, "a\nb"]))))
    emitted, rejects, filtered = expected_results()
    for name, (source_format, data) in inputs.items():
        directory = root / name
        directory.mkdir()
        state, out = run(directory, plan_for(source_format, columns, rules), data)
        assert read_parts(out, "part", state["parts"]) == emitted, name
        actual = [json.loads(line) for line in read_parts(out, "reject", state["parts"])]
        assert actual == rejects, (name, actual)
        assert state["filtered"] == filtered and state["rows"] == len(CASES), (name, state)


def part_row(number):
    kind = number % 3
    if kind == 0:
        return f"{number},0,{PADDING},9\n", None, None
    if kind == 1:
        return f"{number},1,{PADDING},9\n", f'{{"id":{number},"keep":"1","name":"{PADDING}",' \
            '"score":9}', None
    return f"{number},0,{PADDING},bad\n", None, dict(row=number, code="E_CAST", column=4)


def check_counts_across_parts(root):
    kinds = dict(id=("integer", "keep", None, None), keep=("string", "keep", None, "1"),
                 name=("string", "keep", None, None), score=("integer", "keep", None, None))
    plan = plan_for("csv", *rules_for(tuple(kinds), kinds))
    rows = [part_row(number) for number in range(1, PARTS_ROWS + 1)]
    data = "".join(line for line, _, _ in rows).encode()
    state, out = run(root, plan, data)
    emitted = [row for _, row, _ in rows if row]
    rejected = [reject for _, _, reject in rows if reject]
    assert state["parts"] >= 3, state
    assert read_parts(out, "part", state["parts"]) == emitted
    assert [json.loads(s) for s in read_parts(out, "reject", state["parts"])] == rejected
    assert state["rows"] == len(emitted) + len(rejected) + state["filtered"] == PARTS_ROWS, state
    check_resume(root, {p.name: p.read_bytes() for p in out.iterdir()})


def check_resume(root, expected):
    out = root / "out"
    for occurrence in (2, 5, 7):
        for path in out.iterdir():
            path.unlink()
        kill = ["strace", "-f", "-qq", "-o", os.devnull, "-e", "trace=renameat",
                "-e", f"inject=renameat:signal=KILL:when={occurrence}"]
        done = subprocess.run([*kill, BINARY, "run", "plan.json"], cwd=root, capture_output=True,
                              timeout=300)
        assert done.returncode in (-9, 137), (occurrence, done.returncode, done.stderr)
        done = subprocess.run([BINARY, "run", "plan.json"], cwd=root, capture_output=True,
                              timeout=300)
        assert done.returncode == 3, done.stderr
        published = {p.name: p.read_bytes() for p in out.iterdir() if not p.name.startswith(".")}
        assert published == expected, occurrence


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_first_error_wins(root)
        parts = root / "parts"
        parts.mkdir()
        check_counts_across_parts(parts)
    print("PASS: filtered rows stay validated and every row is counted once across restarts")


if __name__ == "__main__":
    main()
