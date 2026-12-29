"""Run every writing command out of disk space, then give the space back.

Linux with strace, passwordless sudo for a loop mount, mkfs.ext4, DuckDB and PyArrow.
PostgreSQL export is included when initdb and psql are on PATH.
Run from the repository root: python3 tests/disk_full_test.py ./blood-etl --report report.json
"""
import argparse
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from disk_full_cases import CASES, ROWS, PostgresExportCase

SYSCALLS = ["openat", "write", "pwrite64", "fsync", "fdatasync", "renameat"]
MOST_CALLS = 3000
EVERY_CALL_UP_TO = 100
SAMPLE_STEP = 10
KIB = 1024
FREE_KIB = [0, 4, 8, 16, 64, 256, 1024, 1536, 2048, 2560, 3072, 3584, 4096, 6144, 8192, 16384]
VOLUME_BYTES = 64 * KIB * KIB


def run_binary(arguments, prefix=()):
    command = [*prefix, str(BINARY), *arguments]
    return subprocess.run(command, capture_output=True, timeout=120).returncode


def reference(case):
    case.reset()
    case.success_exit = run_binary(case.arguments())
    assert case.success_exit in (0, 3), (case.name, "reference run", case.success_exit)
    return case.published()


def judge(case, code, expected):
    if code == case.success_exit:
        assert case.published() == expected, "reported success with wrong output"
        return "succeeded"
    assert code in (1, 2, 127), ("unexpected exit", code)
    case.check_after_failure(expected)
    case.resume(run_binary, expected)
    return "failed and recovered"


def inject_trial(case, expected, point):
    syscall, occurrence = point
    case.reset()
    with tempfile.NamedTemporaryFile() as trace:
        prefix = ["strace", "-f", "-qq", "-o", trace.name, "-e", f"trace={syscall}",
                  "-e", f"inject={syscall}:error=ENOSPC:when={occurrence}"]
        code = run_binary(case.arguments(), prefix)
        if b"(INJECTED)" not in Path(trace.name).read_bytes():
            return None
    return judge(case, code, expected)


def reserve(stream, size):
    while size > 0:
        try:
            return os.posix_fallocate(stream.fileno(), 0, size)
        except OSError:
            size -= 4 * KIB


def fill(volume, free_bytes):
    stats = os.statvfs(volume)
    with (volume / "ballast").open("wb") as stream:
        reserve(stream, stats.f_bavail * stats.f_frsize - free_bytes)


def full_disk_trial(case, expected, free_kib):
    case.reset()
    volume = case.out.parent
    try:
        fill(volume, free_kib * KIB)
        code = run_binary(case.arguments())
    finally:
        (volume / "ballast").unlink(missing_ok=True)
    return judge(case, code, expected)


def attempt(trial, case, arguments):
    try:
        return trial(case, *arguments)
    except Exception as error:
        return f"BROKEN {type(error).__name__}: {str(error)[:200]}"


def record(summary, trial, case):
    label, outcome = trial
    if outcome.startswith("BROKEN"):
        summary["broken"].append(f"{label}: {outcome}")
        return
    summary["outcomes"][outcome] += 1
    files = case.leftovers()
    summary["most_leftover_files"] = max(summary["most_leftover_files"], len(files))
    summary["most_leftover_bytes"] = max(summary["most_leftover_bytes"],
                                         sum(path.stat().st_size for path in files))


def new_summary():
    return dict(outcomes=Counter(), broken=[], most_leftover_files=0, most_leftover_bytes=0)


def sweep_syscall(case, expected, context):
    syscall, summary = context
    sampled = range(EVERY_CALL_UP_TO + SAMPLE_STEP, MOST_CALLS, SAMPLE_STEP)
    for occurrence in [*range(1, EVERY_CALL_UP_TO + 1), *sampled]:
        outcome = attempt(inject_trial, case, (expected, (syscall, occurrence)))
        if outcome is None:
            return
        record(summary, (f"{syscall} #{occurrence}", outcome), case)


def injected_phase(case):
    expected = reference(case)
    summary = new_summary()
    for syscall in SYSCALLS:
        sweep_syscall(case, expected, (syscall, summary))
    return summary


def full_disk_phase(case):
    expected = reference(case)
    summary = new_summary()
    for free_kib in case.free_kib or FREE_KIB:
        outcome = attempt(full_disk_trial, case, (expected, free_kib))
        record(summary, (f"{free_kib} KiB free", outcome), case)
    outcomes = summary["outcomes"]
    if not (outcomes["succeeded"] and outcomes["failed and recovered"]):
        summary["broken"].append("free space ladder did not cross the failure boundary")
    return summary


@contextmanager
def small_volume(root):
    image = root / "volume.img"
    mount = root / "volume"
    mount.mkdir()
    with image.open("wb") as stream:
        stream.truncate(VOLUME_BYTES)
    subprocess.run(["mkfs.ext4", "-q", "-F", "-m", "0", str(image)], check=True)
    subprocess.run(["sudo", "-n", "mount", "-o", "loop", str(image), str(mount)], check=True)
    try:
        owner = f"{os.getuid()}:{os.getgid()}"
        subprocess.run(["sudo", "-n", "chown", owner, str(mount)], check=True)
        yield mount
    finally:
        subprocess.run(["sudo", "-n", "umount", str(mount)], check=True)


@contextmanager
def postgres_cases():
    if not shutil.which("initdb"):
        print("SKIP pg-export: initdb is not on PATH")
        yield CASES
        return
    from connector_test import private_cluster

    with private_cluster() as database:
        os.environ.update(database.env)
        database.sql("CREATE TABLE disk_source AS SELECT id, repeat('a', 1000) AS name "
                     f"FROM generate_series(1, {ROWS}) AS id")
        yield CASES + [PostgresExportCase]


def run_phase(phase, volume, cases):
    results = {}
    with tempfile.TemporaryDirectory() as directory:
        for case_type in cases:
            case = case_type(Path(directory), volume)
            summary = phase(case)
            shutil.rmtree(case.out, ignore_errors=True)
            results[case.name] = summary
            print(phase.__name__, case.name, dict(summary["outcomes"]),
                  "broken:", len(summary["broken"]), "leftovers:", summary["most_leftover_files"],
                  flush=True)
            for line in summary["broken"][:5]:
                print("   ", line, flush=True)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--work", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path, required=True)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=options.work.resolve()) as directory, postgres_cases() as cases:
        root = Path(directory)
        ordinary = root / "ordinary"
        ordinary.mkdir()
        report = dict(injected=run_phase(injected_phase, ordinary, cases))
        with small_volume(root) as volume:
            report["full_disk"] = run_phase(full_disk_phase, volume, cases)
    options.report.write_text(json.dumps(report, indent=1) + "\n")
    broken = sum(len(result["broken"]) for phase in report.values() for result in phase.values())
    print(f"FAIL: {broken} broken trials" if broken else "PASS: every disk-full trial recovered")
    sys.exit(1 if broken else 0)


if __name__ == "__main__":
    BINARY = Path(sys.argv[1]).resolve()
    main()
