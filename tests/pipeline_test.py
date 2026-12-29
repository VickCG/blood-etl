"""Configured pipeline tests for Linux. Pass the release executable as argv[1]."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

exe = Path(sys.argv[1]).resolve()

RESUME_BLOCKS = 64


def test(root):
    source = root / "in"
    out = root / "out"
    out.mkdir()
    config = root / "plan.json"
    plan = dict(version=1, input=str(source), directory=str(out), format="csv",
                output="jsonl", columns=[
                    dict(field="city", alias="label", trim=True, required=True),
                    dict(field="code", alias="key", trim=False, required=False)])

    def call(action, code=0):
        config.write_text(json.dumps(plan))
        proc = subprocess.run([exe, action, out if action == "inspect" else config],
                              capture_output=True, timeout=90)
        assert proc.returncode == code, (action, proc.returncode, proc.stderr)
        if code in (0, 3):
            return json.loads(proc.stdout)

    plan["extra"] = True
    call("validate", 2)
    del plan["extra"]
    assert call("validate") == {"valid": True}
    assert not list(out.iterdir())
    source.write_bytes(' "bad" ,0\r\n" Hà,\n""Nội"" ",01\r\n  ,2\r\nhello,'.encode())
    state = call("run", 3)
    assert state["rows"] == 4 and state["rejected"] == 2, state
    assert state["offset"] == source.stat().st_size
    assert state == call("inspect") == call("run", 3)
    # Pre-typed v2 manifests have no filtered count.
    legacy = dict(state)
    legacy.pop("filtered")
    (out / "manifest.json").write_text(json.dumps(legacy))
    assert call("run", 3) == state
    part = out / "part-0.jsonl"
    assert [json.loads(s) for s in part.read_text().splitlines()] == [
        {"label": 'Hà,\n"Nội"', "key": "01"}, {"label": "hello", "key": ""}]
    plan["columns"][0]["alias"] = "other"
    call("run", 1)
    plan["columns"][0]["alias"] = "label"
    part.write_bytes(part.read_bytes().replace(b"hello", b"HELLO"))
    call("run", 1)

    out = root / "csv"
    out.mkdir()
    plan.update(directory=str(out), format="jsonl", output="csv")
    source.write_bytes(b'{"city":"a,b","code":"x\\"y"}\n{"city":null,"code":"z"}\n{}')
    call("run", 3)
    with (out / "part-0.csv").open(newline="") as stream:
        assert list(csv.reader(stream)) == [["a,b", 'x"y']]

    out = root / "resume"
    out.mkdir()
    plan.update(directory=str(out), format="csv", output="csv")
    row = b'"' + b'x' * 119 + b'\n","ab"\r\n'
    with source.open("wb") as stream:
        for _ in range(RESUME_BLOCKS):
            stream.write(row * 8192)
    call("validate")
    manifest = out / "manifest.json"
    with subprocess.Popen([exe, "run", config]) as child:
        try:
            end = time.monotonic() + 30
            while time.monotonic() < end and child.poll() is None:
                if manifest.exists() and json.loads(manifest.read_text())["parts"]:
                    break
                time.sleep(0.002)
        finally:
            child.kill()
            child.wait()
    partial = call("inspect")
    assert not partial["complete"] and partial["offset"] == partial["rows"] * len(row)
    assert partial["parts"] > 0
    damaged = dict(partial, offset=partial["offset"] + 1)
    manifest.write_text(json.dumps(damaged))
    call("run", 1)
    manifest.write_text(json.dumps(partial))
    first = out / "part-0.csv"
    stamp = first.stat().st_mtime_ns
    final = call("run")
    assert final["complete"] and final["rows"] == RESUME_BLOCKS * 8192
    assert first.stat().st_mtime_ns == stamp
    total = 0
    for index in range(final["parts"]):
        with (out / f"part-{index}.csv").open(newline="") as stream:
            for fields in csv.reader(stream):
                assert fields == ["x" * 119, "ab"]
                total += 1
    assert total == final["rows"]
    print("PASS: validation, CSV, JSONL, checksum, inspect and byte-offset recovery")


with tempfile.TemporaryDirectory() as tmp:
    test(Path(tmp))
