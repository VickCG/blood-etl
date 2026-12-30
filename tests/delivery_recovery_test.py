"""Kill and fail a delivery at every sync and rename, then compare the resumed bundle.

A reader must see either no manifest or a complete verifiable bundle. Linux with strace.
Pass the release executable as argv[1].
"""
import shutil
import sys
import tempfile
from pathlib import Path

from delivery_data import (build_attempt, csv_bytes, delivery_files, publish, read_bundle,
                           run_engine, store)
from policy_data import build_policy_attempt, read_policy_bundle
from processing_data import approve_period, build_period, process, read_processing

BINARY = Path(sys.argv[1]).resolve()
ROWS = 3200
PADDING = "x" * 700
FAULTS = [("fsync", "signal=KILL"), ("fsync", "error=EIO"), ("renameat", "signal=KILL"),
          ("renameat", "error=EIO"), ("openat", "error=ENOSPC"), ("write", "error=ENOSPC")]
SPARSE_AFTER = {"openat": 40, "write": 40}
SPARSE_STEP = 7
MOST_CALLS = 400


def source_rows():
    rows = [store(f"{number:05}", f"Store {number} {PADDING}", f"{number} Long Street")
            for number in range(ROWS)]
    rows.append(store("00001", "Changed", "1 Long Street"))
    rows.append(store("99999", ""))
    return rows


def build(root):
    previous = [(f"old-{number}", dict(sourceRecordId=f"{number:05}", countryCode="VN",
                                       name="Old", address=f"{number} Long Street"))
                for number in range(0, ROWS * 2, 3)]
    attempt = build_attempt(root, "recovery", csv_bytes(source_rows()), baseline=previous)
    attempt.read = read_bundle
    return attempt


def build_processing(root):
    attempt = build_policy_attempt(root, "processing", source_rows())
    attempt.flags = ("--development",)
    attempt.read = read_policy_bundle
    return attempt


def build_ready(root):
    """A first import whose approved period writes ready intents."""
    rows = [row for row in source_rows() if row["store_name"] != "Changed"]
    held = process(BINARY, build_period(root, "waiting", rows), code=3)
    shutil.rmtree(root / "waiting")
    attempt = build_period(root, "approved", rows, decisions=[approve_period(held)])
    attempt.read = read_processing
    return attempt


def reset(attempt):
    for name in ("delivery", "producer-state"):
        shutil.rmtree(attempt.directory / name, ignore_errors=True)


def interrupted(attempt, point):
    syscall, fault, occurrence = point
    with tempfile.NamedTemporaryFile() as trace:
        prefix = ["strace", "-f", "-qq", "-o", trace.name, "-e", f"trace={syscall}",
                  "-e", f"inject={syscall}:{fault}:when={occurrence}"]
        process = run_engine(BINARY, "bundle", attempt.job_path, *attempt.flags, prefix=prefix)
        log = Path(trace.name).read_bytes()
    injected = b"(INJECTED)" in log or b"killed by SIGKILL" in log
    return process, injected


def check_visible(attempt, expected):
    if not (attempt.directory / "delivery" / "manifest.json").exists():
        return
    attempt.read(attempt)
    assert delivery_files(attempt) == expected, "an eligible bundle differs from the reference"


def trial(attempt, expected, point):
    reset(attempt)
    process, injected = interrupted(attempt, point)
    if not injected:
        return False
    assert process.returncode in (1, 2, 3, -9, 137), (point, process.returncode, process.stderr)
    check_visible(attempt, expected)
    if process.returncode == 3:
        assert delivery_files(attempt) == expected, (point, "reported success, wrong output")
    publish(BINARY, attempt, code=3)
    assert delivery_files(attempt) == expected, (point, "resumed delivery differs")
    return True


def sweep(attempt, expected, context):
    syscall, fault = context
    occurrence, trials = 1, 0
    while occurrence < MOST_CALLS * SPARSE_STEP:
        if not trial(attempt, expected, (syscall, fault, occurrence)):
            return trials
        trials += 1
        is_sparse = occurrence >= SPARSE_AFTER.get(syscall, MOST_CALLS)
        occurrence += SPARSE_STEP if is_sparse else 1
    raise AssertionError((context, "sweep did not reach the end of the run"))


def sweep_contract(attempt):
    publish(BINARY, attempt, code=3)
    expected = delivery_files(attempt)
    parts = attempt.read(attempt)["summary"]["streams"]
    assert parts[0]["parts"] >= 2, ("input too small to resume between parts", parts)
    counts = {" ".join(context): sweep(attempt, expected, context) for context in FAULTS}
    assert sum(counts.values()) > 20, counts
    print("interruptions", attempt.directory.name, counts, flush=True)
    return expected


def check_stale_temporary(attempt, expected):
    reset(attempt)
    publish(BINARY, attempt, code=3)
    (attempt.directory / "delivery" / "manifest.json").unlink()
    stale = attempt.directory / "delivery" / "changes" / ".part-000009.jsonl.blood-tmp-1"
    stale.write_bytes(b"left behind")
    publish(BINARY, attempt, code=3)
    assert delivery_files(attempt) == expected
    (attempt.directory / "delivery" / "manifest.json").unlink()
    foreign = attempt.directory / "delivery" / "changes" / "notes.txt"
    foreign.write_bytes(b"not ours")
    process = run_engine(BINARY, "bundle", attempt.job_path)
    assert process.returncode == 1 and process.stderr.startswith(b"E_UNEXPECTED_FILE")
    assert foreign.read_bytes() == b"not ours", "an unknown file is never removed"
    foreign.unlink()
    temporary = attempt.directory / "delivery" / ".manifest.json.blood-tmp-1-2"
    temporary.write_bytes(b"left behind")
    stray = attempt.directory / "delivery" / "notes.txt"
    stray.write_bytes(b"not ours")
    process = run_engine(BINARY, "bundle", attempt.job_path)
    assert process.returncode == 1 and process.stderr.startswith(b"E_UNEXPECTED_FILE")
    assert stray.read_bytes() == b"not ours"
    stray.unlink()
    publish(BINARY, attempt, code=3)
    assert delivery_files(attempt) == expected


def main():
    with tempfile.TemporaryDirectory() as directory:
        attempt = build(Path(directory))
        check_stale_temporary(attempt, sweep_contract(attempt))
        sweep_contract(build_processing(Path(directory)))
        ready = build_ready(Path(directory))
        sweep_contract(ready)
        assert ready.read(ready)["streams"]["ready"], "the swept period released no intent"
    print("PASS: every interrupted delivery resumed to the uninterrupted bundle")


if __name__ == "__main__":
    main()
