"""Interrupt and damage a filtered column selection, then compare with an uninterrupted run.

Kills and fails the run at every sync and rename and after the completion marker, fills the disk,
and checks each state that must be refused. Linux with strace. Pass the release executable as
argv[1].
"""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()
SECRET = "row-secret-4711"
NAME = SECRET + "n" * 2000
ROWS = 30_000
HEADER = ("unused", "id", "keep", "name", "note")
FAULTS = ("signal=KILL", "error=EIO")
SYSCALLS = ("fsync", "renameat")
MOST_CALLS = 100


def source_line(number):
    repeated = number % 5 == 0
    identity = 7 if repeated else number
    if number % 997 == 0:
        return f'x,{identity},1,,"{SECRET}"\n'
    if number % 991 == 0:
        return f"x,{SECRET},1,{NAME},y\n"
    if number % 983 == 0:
        return f'"{SECRET}"broken,{identity},1,{NAME},y\n'
    keep = 0 if number % 11 == 0 else 1
    return f'x,{identity},{keep},{NAME},"quoted, ""{SECRET}"""\n'


def write_source(root, rows=ROWS):
    with (root / "input.csv").open("w") as stream:
        stream.write(",".join(HEADER) + "\n")
        for number in range(1, rows + 1):
            stream.write(source_line(number))


def plan_for(out, output, keep="1"):
    fields = ("id", "keep", "name")
    columns = [dict(field=f, alias=f, trim=False, required=True) for f in fields]
    kinds = dict(id=("integer", None), keep=("string", keep), name=("string", None))
    rules = [dict(kind=kinds[f][0], casing="keep", fallback=None, equals=kinds[f][1])
             for f in fields]
    plan = dict(version=2, input="input.csv", directory=out, format="csv", output=output,
                columns=columns)
    return dict(plan=plan, header=True, rules=rules, source_columns=list(HEADER))


class Job:
    def __init__(self, root, output="jsonl", keep="1"):
        self.root = root
        self.out = root / "out"
        self.plan = plan_for("out", output, keep)
        self.write_plan()

    def write_plan(self):
        (self.root / "plan.json").write_text(json.dumps(self.plan))

    def run(self, prefix=()):
        command = [*prefix, str(BINARY), "run", "plan.json"]
        done = subprocess.run(command, cwd=self.root, capture_output=True, timeout=300)
        assert SECRET.encode() not in done.stderr, ("row content in diagnostics", done.stderr)
        return done.returncode

    def reset(self):
        shutil.rmtree(self.out, ignore_errors=True)
        self.out.mkdir()

    def published(self):
        return {path.name: path.read_bytes() for path in self.out.iterdir()
                if not path.name.startswith(".")}

    def everything(self):
        return {path.name: path.read_bytes() for path in self.out.iterdir()}

    def manifest(self):
        return json.loads((self.out / "manifest.json").read_text())


def injected(syscall, fault, occurrence, trace):
    return ["strace", "-f", "-qq", "-o", trace, "-e", f"trace={syscall}",
            "-e", f"inject={syscall}:{fault}:when={occurrence}"]


def check_committed(job, expected):
    current = job.published()
    if "manifest.json" not in current:
        return
    state = json.loads(current["manifest.json"])
    final = json.loads(expected["manifest.json"])
    assert state["offset"] <= final["offset"] and state["rows"] <= final["rows"], state
    for index in range(state["parts"]):
        names = [n for n in expected if n.startswith((f"part-{index}.", f"reject-{index}."))]
        assert len(names) == 2 and all(current.get(n) == expected[n] for n in names), (
            "committed part differs", index)
    assert not state["complete"] or current == expected, "marked complete too early"


def trial(job, expected, point):
    syscall, fault, occurrence = point
    job.reset()
    with tempfile.NamedTemporaryFile() as trace:
        code = job.run(injected(syscall, fault, occurrence, trace.name))
        is_injected = b"(INJECTED)" in Path(trace.name).read_bytes()
    if code == 3:
        assert job.published() == expected, (point, "reported success, wrong output")
        return is_injected
    assert code in (1, -9, 137), (point, code)
    check_committed(job, expected)
    assert job.run() == 3, (point, "resume failed")
    assert job.published() == expected, (point, "resumed output differs")
    return True


def sweep(job, expected, context):
    syscall, fault = context
    for occurrence in range(1, MOST_CALLS):
        if not trial(job, expected, (syscall, fault, occurrence)):
            return occurrence - 1
    raise AssertionError((context, "sweep did not reach the end of the run"))


def check_after_completion(job, expected):
    job.reset()
    code = job.run(injected("exit_group", "signal=KILL", 1, os.devnull))
    assert code in (-9, 137), code
    assert job.published() == expected, "completion marker is not durable before exit"
    stamps = {path.name: path.stat().st_mtime_ns for path in job.out.iterdir()}
    assert job.run() == 3
    assert {path.name: path.stat().st_mtime_ns for path in job.out.iterdir()} == stamps


def reference(job):
    job.reset()
    assert job.run() == 3
    return job.published()


def check_every_boundary(root):
    for output in ("jsonl", "jsonl.zst"):
        job = Job(root, output)
        expected = reference(job)
        state = json.loads(expected["manifest.json"])
        assert state["parts"] >= 3 and state["filtered"] > 0 and state["rejected"] > 0, state
        counts = {}
        for syscall in SYSCALLS:
            for fault in FAULTS:
                counts[f"{syscall} {fault}"] = sweep(job, expected, (syscall, fault))
        assert all(count > 0 for count in counts.values()), counts
        check_after_completion(job, expected)
        print(output, "parts", state["parts"], "interruptions", counts, flush=True)


def interrupt_after_parts(job, parts):
    job.reset()
    point = ("renameat", "signal=KILL", 3 * parts + 2)
    with tempfile.NamedTemporaryFile() as trace:
        assert job.run(injected(*point, trace.name)) in (-9, 137)
    assert job.manifest()["parts"] == parts


def check_positions_and_stale_files(root):
    job = Job(root)
    expected = reference(job)
    total = json.loads(expected["manifest.json"])["parts"]
    for parts in (0, total // 2, total - 1):
        interrupt_after_parts(job, parts)
        (job.out / ".part-0.jsonl.blood-tmp-stale").write_bytes(b"left behind")
        (job.out / ".manifest.json.blood-tmp-stale").write_bytes(b"{")
        assert job.run() == 3 and job.published() == expected, parts


def assert_refused(job, label):
    before = job.everything()
    assert job.run() == 1, label
    assert job.everything() == before, (label, "a refused run changed the directory")


def check_refusals(root):
    job = Job(root)
    expected = reference(job)
    interrupt_after_parts(job, 2)
    for name in ("part-0.jsonl", "reject-1.jsonl"):
        saved = (job.out / name).read_bytes()
        (job.out / name).unlink()
        assert_refused(job, f"missing {name}")
        (job.out / name).write_bytes(saved[:-1])
        assert_refused(job, f"short {name}")
        (job.out / name).write_bytes(saved)
    holder = os.open(job.out, os.O_RDONLY)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)
        assert_refused(job, "second writer")
    finally:
        os.close(holder)
    original = job.plan
    for changed in (dict(original, source_columns=list(reversed(HEADER))),
                    plan_for("out", "jsonl", "0")):
        job.plan = changed
        job.write_plan()
        assert_refused(job, "incompatible plan")
    job.plan = original
    job.write_plan()
    assert job.run() == 3 and job.published() == expected


def check_exhausted_disk(root):
    job = Job(root)
    expected = reference(job)
    for syscall, occurrence in (("write", 5), ("write", 200), ("fsync", 4), ("openat", 12)):
        job.reset()
        with tempfile.NamedTemporaryFile() as trace:
            code = job.run(injected(syscall, "error=ENOSPC", occurrence, trace.name))
        assert code == 1, (syscall, occurrence, code)
        check_committed(job, expected)
        assert job.run() == 3 and job.published() == expected, (syscall, occurrence)


def check_sparse_output(root):
    job = Job(root)
    fields = dict(job.plan["rules"][1], equals="never")
    job.plan["rules"][1] = fields
    job.write_plan()
    job.reset()
    assert job.run() == 3
    expected = job.published()
    state = job.manifest()
    assert state["rows"] == ROWS and state["filtered"] + state["rejected"] == ROWS, state
    assert all(expected[f"part-{i}.jsonl"] == b"" for i in range(state["parts"]))
    job.reset()
    assert job.run(injected("renameat", "signal=KILL", 1, os.devnull)) in (-9, 137)
    assert job.run() == 3 and job.published() == expected


def main():
    checks = [check_positions_and_stale_files, check_refusals, check_exhausted_disk,
              check_sparse_output, check_every_boundary]
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        write_source(root)
        for check in checks:
            check(root)
            print("ok", check.__name__, flush=True)
    print("PASS: filtered column selections resume to the uninterrupted output")


if __name__ == "__main__":
    main()
