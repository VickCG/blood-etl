"""Decimal casts keep every digit from CSV and JSONL input."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()
EXACT = ["12345678901234567890.123456789012345678", "-0.05", "1.50", "0", "9007199254740993"]
REFUSED = ["1e2", "+1", "007", ".5", "5.", "1,5", "abc", "1234567890" * 4]


def run(root, *args, code=0):
    result = subprocess.run([BINARY, *args], cwd=root, capture_output=True, timeout=60)
    assert result.returncode == code, (args, result.returncode, result.stderr, result.stdout)
    return result.stdout


def write_plan(root, source_format, **rule):
    column = dict(field="amount", alias="amount", trim=False, required=False)
    plan = dict(version=2, input="input", directory="out", format=source_format,
                output="jsonl", columns=[column])
    options = dict(kind="decimal", casing="keep", fallback=None, equals=None, **rule)
    (root / "plan.json").write_text(json.dumps(dict(plan=plan, header=False, rules=[options])))


def project(root, source_format, text):
    directory = Path(tempfile.mkdtemp(dir=root))
    write_plan(directory, source_format)
    (directory / "input").write_text(text)
    (directory / "out").mkdir()
    run(directory, "run", "plan.json", code=3)
    return (directory / "out/part-0.jsonl").read_text(), directory / "out/reject-0.jsonl"


def check_source(root, source_format, lines):
    output, rejects = project(root, source_format, "".join(line + "\n" for line in lines))
    assert output == "".join('{"amount":%s}\n' % amount for amount in EXACT), output
    codes = [json.loads(line)["code"] for line in rejects.read_text().splitlines()]
    assert codes == ["E_CAST"] * len(REFUSED), codes


def check_formats(root):
    quoted = [f'"{value}"' for value in EXACT + REFUSED]
    check_source(root, "csv", quoted)
    check_source(root, "jsonl", ['{"amount":%s}' % value for value in quoted])
    numbers = ['{"amount":%s}' % value for value in EXACT] + [
        '{"amount":"%s"}' % value for value in REFUSED]
    check_source(root, "jsonl", numbers)


def check_sqlite_target_refused(root):
    job = dict(version=3, source=dict(format="csv", path="input"),
               target=dict(type="sqlite", path="target.db", table="money"), state="state",
               columns=dict(id=dict(type="integer"), amount=dict(type="decimal")))
    (root / "job.json").write_text(json.dumps(job))
    run(root, "validate", "job.json", code=2)
    job["target"] = dict(type="postgres", table="money")
    (root / "job.json").write_text(json.dumps(job))
    assert json.loads(run(root, "validate", "job.json")) == dict(valid=True)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_formats(root)
        check_sqlite_target_refused(root)
    print("PASS: decimal casts keep every digit and SQLite targets are refused")


if __name__ == "__main__":
    main()
