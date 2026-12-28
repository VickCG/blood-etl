"""Run on Linux with systemd user scopes, GNU time and 5 GiB of free disk."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

exe = Path(sys.argv[1]).resolve()
full = "--full" in sys.argv[2:]
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    src = root / "input"
    out = root / "out"
    out.mkdir()
    prefix = b'{"name":" test ","padding":"'
    suffix = b'"}\n'
    row = prefix + b'x' * (4096 - len(prefix) - len(suffix)) + suffix
    if full:
        row = b'{"name":"' + b"x" * 4084 + b'"}\n'
    assert len(row) == 4096
    with src.open("wb") as f:
        for _ in range(2048):
            f.write(row * 256)
    plan = dict(version=1, input=str(src), directory=str(out), format="jsonl",
                output="jsonl", columns=[
                    dict(field="name", alias="name" if full else "label", trim=True, required=True)])
    cfg = root / "plan.json"
    cfg.write_text(json.dumps(plan))
    subprocess.run(["systemd-run", "--user", "--scope", "-p", "MemoryMax=512M",
                    "-p", "MemorySwapMax=0", "-p", "CPUQuota=100%",
                    "/usr/bin/time", "-f", "seconds=%e rss_kib=%M",
                    exe, "run", cfg], check=True)
    state = json.loads((out / "manifest.json").read_text())
    assert state["offset"] == src.stat().st_size == 2**31 and state["complete"]
    assert state["rows"] == 524288 and state["rejected"] == 0
    expected = row if full else b'{"label":"test"}\n'
    total = 0
    for i in range(state["parts"]):
        with (out / f"part-{i}.jsonl").open("rb") as f:
            for line in f:
                assert line == expected
                total += 1
    assert total == state["rows"]
    print("Verified", total, "output rows")
