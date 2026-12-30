"""Version 2 development deliveries: held bundles of candidate and rejected rows.

Pass the release executable as argv[1].
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from delivery_data import (Attempt, build_attempt, csv_bytes, delivery_files, publish,
                           read_bundle, run_engine, store)
from policy_data import build_policy_attempt, check_stream_totals, read_policy_bundle

BINARY = Path(sys.argv[1]).resolve()
EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "store-processing"
CASES = {"populated": (0, 3, 0), "blocked": (3, 2, 2), "empty": (0, 0, 0)}
MANY_ROWS = 9000
PADDING = "x" * 600


def develop(attempt, code=0):
    attempt.flags = ("--development",)
    return publish(BINARY, attempt, code=code)


def opened(directory):
    attempt = object.__new__(Attempt)
    attempt.directory = directory
    attempt.job_path = directory / "job.json"
    attempt.job = json.loads(attempt.job_path.read_text())
    return attempt


def check_examples(root):
    for name, (code, valid, rejected) in CASES.items():
        committed = opened(EXAMPLES / name)
        shutil.copytree(committed.directory, root / name,
                        ignore=shutil.ignore_patterns("delivery"))
        rebuilt = opened(root / name)
        process = subprocess.run([str(BINARY), "bundle", "job.json", "--development"],
                                 cwd=rebuilt.directory, capture_output=True)
        assert process.returncode == code, (name, process.returncode, process.stderr)
        result = json.loads(process.stdout)
        assert result["quality_status"] == "hold" and result["state"] == "published"
        assert delivery_files(rebuilt) == delivery_files(committed), (name, "bundle differs")
        counts = read_policy_bundle(committed)["summary"]["counts"]
        assert (counts["valid"], counts["rejected"]) == (valid, rejected), (name, counts)


def check_rows_are_preserved(root):
    codes = [f"{number % (MANY_ROWS - 100):07}" for number in range(MANY_ROWS)]
    rows = [store(code, f"Store {code} {PADDING}") for code in codes]
    attempt = build_policy_attempt(root, "many", rows)
    develop(attempt)
    bundle = read_policy_bundle(attempt)
    candidates = bundle["streams"]["candidates"]
    assert bundle["summary"]["streams"][0]["parts"] >= 2, "input too small to span parts"
    assert [entry["candidate"]["sourceRecordId"] for entry in candidates] == codes
    assert [entry["row"] for entry in candidates] == list(range(1, MANY_ROWS + 1))
    assert all(entry["evidenceRef"] == f"fixture-{entry['row']}" for entry in candidates)
    assert candidates[0]["candidate"]["name"].startswith("Store "), "a label was folded"
    assert candidates[0]["keys"]["name_key"].startswith("store ")


def check_one_primary_error(root):
    rows = [store("", country="vn", lat="200", lng="1"),
            store("002", "", country="vn", lat="200", lng="1"),
            store("003", "", address="", lat="91", lng="1"),
            store("004", address="", lat="91"),
            store("005", lat="91", lng="200"),
            store("006", lat="1", lng="200")]
    old = build_attempt(root, "old-errors", csv_bytes(rows))
    publish(BINARY, old, code=3)
    new = build_policy_attempt(root, "new-errors", rows)
    develop(new, code=3)
    expected = read_bundle(old)["streams"]["rejected"]
    found = read_policy_bundle(new)["streams"]["rejected"]
    assert found == expected and [entry["row"] for entry in found] == [1, 2, 3, 4, 5, 6]


def check_broken_input_fails_the_run(root):
    good = csv_bytes([store("001")])
    for name, source, code in [("quote", good + b'002,VN,"open\n', b"E_SOURCE:"),
                               ("bytes", good + b"002,VN,\xff,a,,\n", b"E_SOURCE_ENCODING:")]:
        attempt = build_policy_attempt(root, name, source=source)
        process = run_engine(BINARY, "bundle", attempt.job_path, "--development")
        assert process.returncode == 1 and process.stderr.startswith(code), (name, process.stderr)
        assert not (attempt.directory / "delivery" / "manifest.json").exists(), name


def check_replay_and_refusals(root):
    attempt = build_policy_attempt(root, "replay", [store("001")])
    first = develop(attempt)
    files = delivery_files(attempt)
    assert develop(attempt) == first and delivery_files(attempt) == files
    status = run_engine(BINARY, "bundle-status", attempt.directory)
    assert json.loads(status.stdout)["state"] == "published"

    plain = run_engine(BINARY, "bundle", attempt.job_path)
    assert plain.returncode == 1 and plain.stderr.startswith(b"E_UNSUPPORTED:"), plain.stderr
    (attempt.directory / "input" / "stores.csv").write_bytes(csv_bytes([store("002")]))
    changed = run_engine(BINARY, "bundle", attempt.job_path, "--development")
    assert changed.returncode == 1 and changed.stderr.startswith(b"E_INPUT_CHANGED:")
    assert delivery_files(attempt) == files


def check_version_1_has_no_development_mode(root):
    attempt = build_attempt(root, "version-1", csv_bytes([store("001")]))
    process = run_engine(BINARY, "bundle", attempt.job_path, "--development")
    assert process.returncode == 2 and not process.stdout, process.stderr
    assert not (attempt.directory / "delivery").exists()


def refuses_to_read(attempt, edit):
    path = attempt.directory / "delivery" / "manifest.json"
    original = path.read_bytes()
    edit(path)
    try:
        read_policy_bundle(attempt)
    except (AssertionError, OSError, KeyError):
        path.write_bytes(original)
        return True
    return False


def check_reader_refusals(root):
    attempt = build_policy_attempt(root, "reader", [store("001")])
    develop(attempt)
    for old, new in [(b'"contract_version":"2.0"', b'"contract_version":"3.0"'),
                     (b'"completion":"complete"', b'"completion":"partial"')]:
        assert refuses_to_read(attempt, lambda path: path.write_bytes(
            path.read_bytes().replace(old, new))), new
    assert refuses_to_read(attempt, lambda path: path.unlink())
    only_candidates = dict(streams=[dict(stream="candidates", parts=0, rows=0)])
    try:
        check_stream_totals([], only_candidates)
    except AssertionError:
        return
    raise AssertionError("a delivery without a mandatory stream was read")


def main():
    for check in (check_examples, check_rows_are_preserved, check_one_primary_error,
                  check_broken_input_fails_the_run, check_replay_and_refusals,
                  check_version_1_has_no_development_mode, check_reader_refusals):
        with tempfile.TemporaryDirectory() as directory:
            check(Path(directory))
        print("ok", check.__name__, flush=True)
    print("PASS: version 2 development deliveries")


if __name__ == "__main__":
    main()
