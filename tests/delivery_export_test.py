"""CSV exports of a published version 2 delivery, checked against its JSONL.

Pass the release executable as argv[1].
"""
import csv
import io
import json
import sys
import tempfile
from pathlib import Path

from delivery_data import (build_attempt, csv_bytes, delivery_files, publish, run_engine, sha256,
                           store)
from processing_data import applied, approve_period, build_period, empty_state, process

BINARY = Path(sys.argv[1]).resolve()
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
COLUMNS = dict(
    changes=["source_record_id", "entity_key", "classification", "formatting_only", "actionable",
             "needs_review", "changed_fields", "reasons", "before_ref", "after_ref",
             "decision_refs", "rules_version"],
    review=["case_id", "kind", "subject", "fingerprint", "reasons", "revision", "actions",
            "blocking", "refs", "members"],
    rejected=["row", "evidenceRef", "code", "field"])
RELAXED = dict(max_decline_percent=100, max_reject_percent=100)


def shop(code, name=None):
    return store(code, name=name or f"Sample Tea {code}", address=f"{code} Example Street")


def exported_attempt(root):
    rows = [shop("001"), shop("002"), shop("003")]
    held = process(BINARY, build_period(root, "first-held", rows))
    approval = [approve_period(held)]
    passed = process(BINARY, build_period(root, "first", rows, decisions=approval))
    state = applied(empty_state(), passed)

    later = [shop("001", name="Renamed, \"Quoted\" Tea"), shop("002"), shop("=1+1"),
             shop("004", name=" "), shop("002", name="Another Name")]
    attempt = build_period(root, "second", later, state=state, thresholds=RELAXED)
    return attempt, process(BINARY, attempt, code=3)


def export(directory, code=0):
    result = run_engine(BINARY, "bundle-export", directory)
    assert result.returncode == code, (result.returncode, result.stdout, result.stderr)
    return result


def cell_matches(cell, value):
    if value is None:
        return cell == ""
    if isinstance(value, bool):
        return cell == ("true" if value else "false")
    if isinstance(value, list):
        return json.loads(cell) == value
    text = str(value)
    return cell == ("'" + text if text.startswith(FORMULA_PREFIXES) else text)


def check_table(attempt, entry, records):
    data = (attempt.directory / entry["path"]).read_bytes()
    assert (len(data), sha256(data)) == (entry["bytes"], entry["sha256"]), entry
    header, *rows = list(csv.reader(io.StringIO(data.decode("utf-8"), newline="")))
    name = Path(entry["path"]).stem
    assert header == COLUMNS[name], header
    assert len(rows) == entry["rows"] == len(records), (name, len(rows), len(records))
    for row, record in zip(rows, records):
        for column, cell in zip(header, row):
            assert cell_matches(cell, record.get(column)), (name, column, cell, record.get(column))


def exported_files(attempt):
    root = attempt.directory / "exports"
    return {path.name: path.read_bytes() for path in sorted(root.iterdir())}


def check_exports_follow_the_delivery(root):
    attempt, bundle = exported_attempt(root)
    published = delivery_files(attempt)
    index = json.loads(export(attempt.directory).stdout)
    assert index["manifest_sha256"] == bundle["manifest_sha256"]
    assert [entry["path"] for entry in index["files"]] == [f"exports/{name}.csv" for name in COLUMNS]
    for entry, name in zip(index["files"], COLUMNS):
        assert entry["rows"] > 0, f"the scenario produces no {name} row"
        check_table(attempt, entry, bundle["streams"][name])
    assert json.loads((attempt.directory / "exports" / "index.json").read_bytes()) == index
    assert b'"\'=1+1"' in (attempt.directory / "exports" / "changes.csv").read_bytes()

    first = exported_files(attempt)
    export(attempt.directory)
    assert exported_files(attempt) == first, "a second export differs"
    assert delivery_files(attempt) == published, "an export changed the delivery"


def check_refused_exports(root):
    attempt, bundle = exported_attempt(root)
    changes = next((attempt.directory / "delivery" / "changes").iterdir())
    changes.write_bytes(changes.read_bytes() + b"{}\n")
    assert export(attempt.directory, code=1).stderr.startswith(b"E_STATE:")
    assert not (attempt.directory / "exports").exists()

    (attempt.directory / "delivery" / "manifest.json").unlink()
    assert export(attempt.directory, code=1).stderr.startswith(b"E_STATE:")

    older = build_attempt(root, "older", csv_bytes([shop("001")]), mode="ingestion")
    publish(BINARY, older)
    assert export(older.directory, code=1).stderr.startswith(b"E_CONTRACT:")


CHECKS = [check_exports_follow_the_delivery, check_refused_exports]


def main():
    for check in CHECKS:
        with tempfile.TemporaryDirectory() as work:
            check(Path(work))
        print(f"ok {check.__name__}", flush=True)


if __name__ == "__main__":
    main()
