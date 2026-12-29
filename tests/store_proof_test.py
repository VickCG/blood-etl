"""Run a tiny store snapshot through an ordinary typed plan, without a database.

Pass the release executable as argv[1].
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BINARY = Path(sys.argv[1]).resolve()
FIELDS = ["sourceRecordId", "countryCode", "name", "address"]
SOURCE = ('sourceRecordId,countryCode,name,address\n'
          '001,VN,"  Padded Name  ",10 Example Street\n'
          '002,VN,Sample Tea,"12 Lý Quốc Sư, Hà Nội"\n'
          '003,VN,"   ",3 Station Road\n')
EXPECTED = [
    dict(sourceRecordId="001", countryCode="VN", name="Padded Name", address="10 Example Street"),
    dict(sourceRecordId="002", countryCode="VN", name="Sample Tea",
         address="12 Lý Quốc Sư, Hà Nội"),
]


def typed_plan():
    columns = [dict(field=name, alias=name, trim=True, required=True) for name in FIELDS]
    rule = dict(kind="string", casing="keep", fallback=None, equals=None)
    plan = dict(version=2, input="stores.csv", directory="out", format="csv", output="jsonl",
                columns=columns)
    return dict(plan=plan, header=True, rules=[rule] * len(FIELDS))


def run(root):
    return subprocess.run([str(BINARY), "run", "plan.json"], cwd=root, capture_output=True)


def read_output(root, pattern):
    paths = sorted((root / "out").glob(pattern))
    return [json.loads(line) for path in paths for line in path.read_text().splitlines()]


def check_proof(root):
    (root / "stores.csv").write_text(SOURCE, encoding="utf-8")
    (root / "plan.json").write_text(json.dumps(typed_plan()))
    (root / "out").mkdir()

    first = run(root)
    assert first.returncode == 3, (first.returncode, first.stderr)
    summary = json.loads(first.stdout)
    assert (summary["rows"], summary["rejected"], summary["filtered"]) == (3, 1, 0), summary
    assert read_output(root, "part-*.jsonl") == EXPECTED
    rejects = read_output(root, "reject-*.jsonl")
    assert [(entry["row"], entry["column"]) for entry in rejects] == [(3, 3)], rejects

    published = {path.name: path.read_bytes() for path in (root / "out").iterdir()}
    again = run(root)
    assert again.returncode == 3 and json.loads(again.stdout) == summary, again
    assert {path.name: path.read_bytes() for path in (root / "out").iterdir()} == published

    (root / "stores.csv").write_text(SOURCE[:-20], encoding="utf-8")
    changed = run(root)
    assert changed.returncode == 1, ("a truncated source must not resume", changed)
    assert {path.name: path.read_bytes() for path in (root / "out").iterdir()} == published


def main():
    with tempfile.TemporaryDirectory() as directory:
        check_proof(Path(directory))
    print("PASS: tiny store proof")


if __name__ == "__main__":
    main()
