"""A run that cannot continue safely must fail and leave committed files unchanged.

Linux. Pass the release executable as argv[1].
"""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

BINARY = Path(sys.argv[1]).resolve()
MAX_RECORD_BYTES = 1_048_576
ROWS = 262_144


class Job:
    def __init__(self, root):
        self.source = root / "input.jsonl"
        self.out = root / "out"
        self.out.mkdir()
        self.config = root / "plan.json"
        columns = [dict(field="name", alias="name", trim=False, required=True)]
        self.config.write_text(json.dumps(dict(
            version=1, input=str(self.source), directory=str(self.out),
            format="jsonl", output="jsonl", columns=columns)))

    def run(self, code=0):
        result = subprocess.run([BINARY, "run", self.config], capture_output=True, timeout=90)
        assert result.returncode == code, (result.returncode, result.stderr, result.stdout)
        if code:
            assert not result.stdout, result.stdout
            return None
        return json.loads(result.stdout)

    def files(self):
        return {path.name: path.read_bytes() for path in self.out.iterdir()}

    def manifest(self):
        path = self.out / "manifest.json"
        return json.loads(path.read_text()) if path.exists() else None

    def interrupt_after_first_part(self):
        with subprocess.Popen([BINARY, "run", self.config], stdout=subprocess.DEVNULL) as child:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and child.poll() is None:
                if self.manifest() and self.manifest()["parts"]:
                    break
                time.sleep(0.001)
            child.kill()
        assert not self.manifest()["complete"], "the run finished before it could be interrupted"


def record(name):
    return json.dumps(dict(name=name), separators=(",", ":")).encode() + b"\n"


def check_record_limit(root):
    job = Job(root)
    padding = MAX_RECORD_BYTES - len(record("")) + 1
    job.source.write_bytes(record("a" * padding))
    assert job.run()["rows"] == 1

    root = root / "over"
    root.mkdir()
    job = Job(root)
    job.source.write_bytes(record("first") + record("a" * (padding + 1)) + record("last"))
    job.run(code=1)
    assert not job.manifest()["complete"]
    before = job.files()
    job.run(code=1)
    assert job.files() == before


def check_changed_input(root):
    job = Job(root)
    with job.source.open("wb") as stream:
        for _ in range(16):
            stream.write(record("a" * 120) * (ROWS // 16))
    job.interrupt_after_first_part()
    with job.source.open("ab") as stream:
        stream.write(record("appended"))
    before = job.files()
    job.run(code=1)
    assert job.files() == before


def check_damaged_manifest(root):
    job = Job(root)
    job.source.write_bytes(record("a") + record("b"))
    job.run()
    path = job.out / "manifest.json"
    original = path.read_bytes()
    wrong_count = original.replace(b'"rows":2', b'"rows":1')
    assert wrong_count != original
    for damaged in (b"", b"{", original[:len(original) // 2], wrong_count):
        path.write_bytes(damaged)
        before = job.files()
        job.run(code=1)
        assert job.files() == before, damaged
    path.write_bytes(original)
    assert job.run()["complete"]


def check_second_writer(root):
    job = Job(root)
    job.source.write_bytes(record("a"))
    holder = os.open(job.out, os.O_RDONLY)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)
        job.run(code=1)
        assert job.files() == {}
    finally:
        os.close(holder)
    assert job.run()["rows"] == 1


def check_finished_job(root):
    job = Job(root)
    job.source.write_bytes(record("a") + record("b"))
    first = job.run()
    stamps = {path.name: path.stat().st_mtime_ns for path in job.out.iterdir()}
    assert job.run() == first
    assert {path.name: path.stat().st_mtime_ns for path in job.out.iterdir()} == stamps


def main():
    checks = [check_record_limit, check_changed_input, check_damaged_manifest,
              check_second_writer, check_finished_job]
    with tempfile.TemporaryDirectory() as directory:
        for check in checks:
            root = Path(directory) / check.__name__
            root.mkdir()
            check(root)
    print("PASS: oversized record, changed input, damaged manifest, second writer and finished job")


if __name__ == "__main__":
    main()
