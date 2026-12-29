"""Run a fixed-width CSV filter pilot on Linux with GNU time and systemd."""

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


def prepare(root, rows):
    fields = ("id", "flag", "payload")
    columns = [dict(field=k, alias=k, trim=False, required=True) for k in fields]
    plan = dict(version=2, input="input.csv", directory="out", format="csv",
                output="jsonl", columns=columns)
    rules = [dict(kind="string", casing="keep", fallback=None,
                  equals="1" if k == "flag" else None) for k in fields]
    (root / "plan.json").write_text(json.dumps(dict(plan=plan, header=False, rules=rules)))
    with (root / "input.csv").open("wb") as stream:
        for index in range(rows):
            stream.write(f"{index:010},{index % 2},".encode() + b"x" * 186 + b"\n")


def verify(out, report, rows):
    if (report["rows"], report["filtered"], report["rejected"]) != (rows, rows // 2, 0):
        raise ValueError("Unexpected row counts")
    parts = (out / f"part-{i}.jsonl" for i in range(report["parts"]))
    count = 0
    for part in parts:
        count = check_part(part, count)
    if count != rows // 2:
        raise ValueError("Unexpected output size")


def check_part(part, count):
    with part.open("rb") as stream:
        for line in stream:
            expected = dict(id=f"{2 * count + 1:010}", flag="1", payload="x" * 186)
            if json.loads(line) != expected:
                raise ValueError(f"Invalid output at row {count + 1}")
            count += 1
    return count


def measure(root, binary, size_mb):
    out = root / "out"
    out.mkdir()
    command = ["systemd-run", "--user", "--scope", "-q", "-p", "CPUQuota=100%",
               "-p", "MemoryMax=512M", "-p", "MemorySwapMax=0",
               "/usr/bin/time", "-f", "%e %M", "-o", "time", str(binary), "run", "plan.json"]
    result = subprocess.run(command, cwd=root, stdout=subprocess.PIPE, check=True)
    seconds, rss = (root / "time").read_text().split()
    verify(out, json.loads(result.stdout), size_mb * 5000)
    print(json.dumps(dict(input_mb=size_mb, seconds=float(seconds), peak_rss_kib=int(rss),
                          mb_per_second=round(size_mb / float(seconds), 2))), flush=True)
    shutil.rmtree(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--size-mb", type=int, choices=[100, 1000, 5000, 10000, 100000], default=100)
    parser.add_argument("--work", type=Path, default=Path.cwd())
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.work) as directory:
        root = Path(directory)
        if shutil.disk_usage(root).free < args.size_mb * 1_700_000 + 2**30:
            parser.error("Insufficient free space for input, output and reserve")
        prepare(root, args.size_mb * 5000)
        for _ in range(5):
            measure(root, args.binary.resolve(), args.size_mb)


if __name__ == "__main__":
    main()
