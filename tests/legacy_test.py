"""Linux integration checks. Run with python3 tests/legacy_test.py ./blood-etl."""
import os
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

binary = Path(sys.argv[1]).resolve()


def check(root):
    src = root / "input"
    out = root / "out"
    out.mkdir()
    cmd = [binary, "run", src, out]

    def run(code):
        result = subprocess.run(cmd, capture_output=True, timeout=60)
        assert result.returncode == code, (result.returncode, result.stderr)
        return json.loads(result.stdout) if code in (0, 3) else None

    assert subprocess.run([binary], capture_output=True).returncode == 2
    src.write_bytes(b"")
    assert run(0)["parts"] == 0
    src.write_bytes(b"bad\n")
    run(1)
    out = root / "mixed"
    out.mkdir()
    cmd[-1] = out
    src.write_bytes(b'{"id":0,"name":" A "}\r\nbad\n{"id":2,"name":" "}')
    assert run(3)["rejected"] == 2
    assert (out / "reject-0.jsonl").read_bytes() == b"2\n3\n"
    assert (out / "part-0.jsonl").read_bytes() == b'{"id":0,"name":"A"}\n'
    out = root / "restart"
    out.mkdir()
    cmd[-1] = out
    row = b'{"id":1,"name":"' + b"x" * 109 + b'"}\n'
    with src.open("wb") as stream:
        for _ in range(32):
            stream.write(row * 8192)
    manifest = out / "manifest.json"
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as child:
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and child.poll() is None:
                if manifest.exists() and json.loads(manifest.read_text())["parts"]:
                    break
                time.sleep(0.001)
            assert child.poll() is None
        finally:
            child.kill()
            child.wait()
    checkpoint = json.loads(manifest.read_text())
    assert 0 < checkpoint["parts"] < 32 and not checkpoint["complete"]
    first = out / "part-0.jsonl"
    before = first.stat().st_mtime_ns
    result = run(0)
    assert result["complete"] and result["parts"] == 32 and result["rows"] == 262144
    for i in range(32):
        assert (out / f"part-{i}.jsonl").read_bytes() == row * 8192
    assert run(0) == result and first.stat().st_mtime_ns == before
    fd = os.open(out, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        run(1)
    finally:
        os.close(fd)
    first.write_bytes(b"corrupt")
    run(1)
    assert first.read_bytes() == b"corrupt"
    print("PASS: CLI, rejects, changed source, SIGKILL, replay, lock and corrupt part")


with tempfile.TemporaryDirectory() as directory:
    check(Path(directory))
