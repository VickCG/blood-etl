"""Recovery experiment for Linux: kill a run repeatedly, resume it and compare every row.

Needs systemd user scopes, strace and free disk of about 1.3 times the input size.
Run from the repository root: python3 tests/recovery_test.py ./blood-etl --work DIR --report report.json
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import signal
import subprocess
import tempfile
import time

from recovery_data import plan_for, source_rows

LIMITS = ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=512M",
          "-p", "MemorySwapMax=0", "-p", "CPUQuota=100%"]
INJECTIONS = {"part-rename": ("renameat", 3, -2), "reject-rename": ("renameat", 3, -1),
              "manifest-rename": ("renameat", 3, 0), "manifest-dirsync": ("fsync", 6, 0)}
PUBLISHED = {"part-rename": "none", "reject-rename": "part",
             "manifest-rename": "part+reject", "manifest-dirsync": "none"}
SCHEDULE = list(INJECTIONS) * 4 + ["during-run"] * 10 + ["during-startup"] * 4
RUN_TIMEOUT_SECONDS = 900


class Job:
    def __init__(self, binary, directory):
        self.binary = binary
        self.out = directory / "out"
        self.source = directory / "input.jsonl"
        self.config = directory / "plan.json"
        self.config.write_text(json.dumps(plan_for(self.source, self.out)))

    def command(self):
        return [str(self.binary), "run", str(self.config)]

    def manifest(self):
        path = self.out / "manifest.json"
        return json.loads(path.read_text()) if path.exists() else None

    def parts(self):
        manifest = self.manifest()
        return manifest["parts"] if manifest else 0


def inject(syscall, occurrence):
    return ["strace", "-f", "-qq", "-o", os.devnull, "-e", f"trace={syscall}",
            "-e", f"inject={syscall}:signal=KILL:when={occurrence}"]


def supervise(job, prefix, should_kill):
    started = time.monotonic()
    first_parts = job.parts()
    first_commit = None
    child = subprocess.Popen(LIMITS + prefix + job.command(), stdout=subprocess.DEVNULL)
    while True:
        pid, status = os.waitpid(child.pid, os.WNOHANG)
        if pid:
            break
        parts = job.parts()
        elapsed = time.monotonic() - started
        if parts > first_parts and first_commit is None:
            first_commit = elapsed
        if elapsed > RUN_TIMEOUT_SECONDS or should_kill(parts, elapsed):
            os.kill(child.pid, signal.SIGKILL)
        time.sleep(0.002)
    child.returncode = os.waitstatus_to_exitcode(status)
    return dict(exit=child.returncode, seconds=round(time.monotonic() - started, 3),
                first_commit_seconds=first_commit and round(first_commit, 3))


def never(parts, elapsed):
    return False


def run_measured(job):
    record = job.out.parent / "peak-rss"
    result = supervise(job, ["/usr/bin/time", "-o", str(record), "-f", "%M"], never)
    return dict(result, rss_kib=int(record.read_text().split()[-1]))


def write_source(job, seed, size_bytes):
    with job.source.open("wb") as stream:
        for line, _ in source_rows(seed, size_bytes):
            stream.write(line)


def digest_outputs(job):
    digests = {}
    for path in sorted(job.out.glob("*-*.jsonl")):
        with path.open("rb") as stream:
            digests[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return digests


def run_baseline(job):
    job.out.mkdir()
    result = run_measured(job)
    assert result["exit"] == 3, result
    baseline = dict(result=result, manifest=job.manifest(), digests=digest_outputs(job))
    shutil.rmtree(job.out)
    job.out.mkdir()
    return baseline


def measure_directory(job):
    files = list(job.out.iterdir())
    leftovers = [path for path in files if ".blood-tmp-" in path.name]
    return dict(output_bytes=sum(path.stat().st_size for path in files),
                leftover_files=len(leftovers))


def write_times(job):
    return {path.name: path.stat().st_mtime_ns for path in job.out.iterdir()}


def published_state(job, index, earlier):
    current = write_times(job)
    names = [f"part-{index}.jsonl", f"reject-{index}.jsonl"]
    fresh = [name for name in names if current.get(name) != earlier.get(name)]
    return ["none", "part", "part+reject"][len(fresh)]


def plan_interruption(kind, rng, largest_step):
    if kind in INJECTIONS:
        syscall, stride, shift = INJECTIONS[kind]
        batch = rng.randint(1, largest_step)
        return inject(syscall, stride * batch + shift), never, batch
    if kind == "during-startup":
        delay = rng.uniform(0.005, 0.4)
        return [], lambda parts, elapsed: elapsed >= delay, None
    return [], None, rng.randint(1, largest_step)


def interrupt(job, kind, plan):
    prefix, should_kill, batch = plan
    before = job.parts()
    target = before + (batch or 0)
    if should_kill is None:
        def should_kill(parts, elapsed):
            return parts >= target
    earlier = write_times(job)
    result = supervise(job, prefix, should_kill)
    assert result["exit"] == -signal.SIGKILL, (kind, "was not interrupted", result)
    after = job.parts()
    if kind in INJECTIONS:
        committed = target if kind == "manifest-dirsync" else target - 1
        assert after == committed, (kind, before, batch, after)
    uncommitted = published_state(job, after, earlier)
    assert kind not in PUBLISHED or uncommitted == PUBLISHED[kind], (kind, uncommitted)
    return dict(result, kind=kind, parts_before=before, parts_after=after,
                uncommitted=uncommitted, **measure_directory(job))


def run_interruptions(job, rng, total_parts):
    schedule = list(SCHEDULE)
    rng.shuffle(schedule)
    records = []
    for number, kind in enumerate(schedule, 1):
        remaining = total_parts - job.parts()
        largest_step = max(1, remaining * 2 // (len(schedule) - number + 3))
        record = interrupt(job, kind, plan_interruption(kind, rng, largest_step))
        records.append(record)
        print(number, kind, record["parts_before"], "->", record["parts_after"],
              "uncommitted:", record["uncommitted"], flush=True)
    return records


def stored_lines(job, prefix, parts):
    for index in range(parts):
        with (job.out / f"{prefix}-{index}.jsonl").open("rb") as stream:
            yield from stream


def check_row(position, outcome, streams):
    emitted, rejected = streams
    if outcome[0] == "emit":
        actual = json.loads(next(emitted))
        assert actual == outcome[1] and list(actual) == list(outcome[1]), (position, actual)
    if outcome[0] == "reject":
        actual = json.loads(next(rejected))
        assert actual == dict(row=position, code=outcome[1], column=outcome[2]), (position, actual)


def verify_reference(job, seed, size_bytes):
    manifest = job.manifest()
    streams = (stored_lines(job, "part", manifest["parts"]),
               stored_lines(job, "reject", manifest["parts"]))
    counts = dict(rows=0, emit=0, reject=0, filter=0)
    for position, (_, outcome) in enumerate(source_rows(seed, size_bytes), 1):
        check_row(position, outcome, streams)
        counts["rows"] += 1
        counts[outcome[0]] += 1
    assert next(streams[0], None) is None and next(streams[1], None) is None
    assert manifest["complete"] and manifest["offset"] == job.source.stat().st_size
    assert (manifest["rows"], manifest["rejected"], manifest["filtered"]) == (
        counts["rows"], counts["reject"], counts["filter"])
    return counts


def check_first_checkpoint(binary, directory):
    directory.mkdir()
    job = Job(binary, directory)
    write_source(job, 1, 100_000)
    job.out.mkdir()
    killed = supervise(job, inject("renameat", 1), never)
    assert killed["exit"] == -signal.SIGKILL and job.manifest() is None, killed
    resumed = supervise(job, [], never)
    return dict(resumed_exit=resumed["exit"], leftovers=sorted(p.name for p in job.out.iterdir()),
                recovered=resumed["exit"] == 3)


def experiment(binary, directory, options):
    size_bytes = options.size_mib * 1024 * 1024
    job = Job(binary, directory)
    write_source(job, options.seed, size_bytes)
    baseline = run_baseline(job)
    print("baseline", baseline["result"], "parts", baseline["manifest"]["parts"], flush=True)
    rng = random.Random(options.seed)
    records = run_interruptions(job, rng, baseline["manifest"]["parts"])
    final = run_measured(job)
    assert final["exit"] == 3, final
    assert job.manifest() == baseline["manifest"], "manifest differs from the uninterrupted run"
    assert digest_outputs(job) == baseline["digests"], "output bytes differ"
    counts = verify_reference(job, options.seed, size_bytes)
    return dict(input_bytes=job.source.stat().st_size, counts=counts, baseline=baseline["result"],
                manifest=baseline["manifest"], final=final, interruptions=records,
                end=measure_directory(job))


def summarize(report):
    records = report["interruptions"]
    untraced = [record for record in records if record["kind"].startswith("during")]
    restarts = sorted(record["first_commit_seconds"] for record in untraced
                      if record["first_commit_seconds"] is not None)
    attempts = sum(record["seconds"] for record in records) + report["final"]["seconds"]
    return dict(uninterrupted_seconds=report["baseline"]["seconds"],
                all_attempts_seconds=round(attempts, 1),
                restart_to_first_commit_seconds=[restarts[0], restarts[len(restarts) // 2],
                                                 restarts[-1]],
                peak_rss_kib=max(report["baseline"]["rss_kib"], report["final"]["rss_kib"]),
                peak_output_bytes=max(record["output_bytes"] for record in records),
                leftover_files=report["end"]["leftover_files"],
                parts_reached_by_last_kill=records[-1]["parts_after"],
                total_parts=report["manifest"]["parts"])


def parse_options():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--work", type=Path, default=Path.cwd())
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--size-mib", type=int, default=2048)
    parser.add_argument("--seed", type=int, default=20261228)
    return parser.parse_args()


def main():
    options = parse_options()
    binary = options.binary.resolve()
    with tempfile.TemporaryDirectory(dir=options.work.resolve()) as directory:
        root = Path(directory)
        first = check_first_checkpoint(binary, root / "first")
        print("first checkpoint interruption:", first, flush=True)
        report = experiment(binary, root, options)
    report.update(seed=options.seed, first_checkpoint=first, kernel=platform.release(),
                  binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                  limits=LIMITS[4:])
    report["summary"] = summarize(report)
    print(json.dumps(report["summary"]))
    options.report.write_text(json.dumps(report, indent=1) + "\n")
    print("PASS: 30 interruptions match the uninterrupted run and the independent reference")
    if not first["recovered"]:
        raise SystemExit("FAIL: a run killed before its first checkpoint cannot resume")


if __name__ == "__main__":
    main()
