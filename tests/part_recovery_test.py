"""Kill and fail a multi-part run at every sync and rename, then compare the resumed output.

A part is synced while the next one is filled, so each interruption can leave two parts
unpublished. Linux with strace. Pass the release executable as argv[1].
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BINARY = Path(sys.argv[1]).resolve()
ROWS = 40_000
NAME = "n" * 1000
OUTPUTS = ["jsonl", "csv", "jsonl.zst", "csv.zst"]
FAULTS = ["signal=KILL", "error=EIO"]
SYSCALLS = ["fsync", "renameat"]
MOST_CALLS = 100


def write_source(root):
    with (root / "input.csv").open("w") as stream:
        for number in range(ROWS):
            row = f"{number},{NAME}\n" if number % 700 else f"{number},\n"
            stream.write(row)


def write_plan(root, output):
    columns = [dict(field=f, alias=f, trim=False, required=True) for f in ("id", "name")]
    plan = dict(version=1, input="input.csv", directory=output, format="csv", output=output,
                columns=columns)
    (root / f"{output}.json").write_text(json.dumps(plan))


def run(root, output, prefix=()):
    command = [*prefix, str(BINARY), "run", f"{output}.json"]
    return subprocess.run(command, cwd=root, capture_output=True, timeout=120).returncode


def reset(directory):
    directory.mkdir(exist_ok=True)
    for path in directory.iterdir():
        path.unlink()


def published(directory):
    return {path.name: path.read_bytes() for path in directory.iterdir()
            if not path.name.startswith(".")}


def check_committed(directory, expected):
    current = published(directory)
    if "manifest.json" not in current:
        return
    state = json.loads(current["manifest.json"])
    for index in range(state["parts"]):
        names = [n for n in expected if n.startswith((f"part-{index}.", f"reject-{index}."))]
        assert len(names) == 2 and all(current.get(n) == expected[n] for n in names), (
            "committed part differs", index)


def trial(root, output, expected, point):
    syscall, fault, occurrence = point
    directory = root / output
    reset(directory)
    with tempfile.NamedTemporaryFile() as trace:
        prefix = ["strace", "-f", "-qq", "-o", trace.name, "-e", f"trace={syscall}",
                  "-e", f"inject={syscall}:{fault}:when={occurrence}"]
        code = run(root, output, prefix)
        log = Path(trace.name).read_bytes()
    if code == 3:
        assert published(directory) == expected, (output, point, "reported success, wrong output")
        return b"(INJECTED)" in log
    assert code in (1, -9, 137), (output, point, code)
    check_committed(directory, expected)
    assert run(root, output) == 3, (output, point, "resume failed")
    assert published(directory) == expected, (output, point, "resumed output differs")
    return True


def sweep(root, output, expected, context):
    syscall, fault = context
    for occurrence in range(1, MOST_CALLS):
        if not trial(root, output, expected, (syscall, fault, occurrence)):
            return occurrence - 1
    raise AssertionError((output, context, "sweep did not reach the end of the run"))


def check_output(root, output):
    write_plan(root, output)
    directory = root / output
    reset(directory)
    assert run(root, output) == 3
    expected = published(directory)
    parts = json.loads(expected["manifest.json"])["parts"]
    assert parts >= 3, (output, "input too small to sync one part while filling the next", parts)
    counts = {}
    for syscall in SYSCALLS:
        for fault in FAULTS:
            counts[f"{syscall} {fault}"] = sweep(root, output, expected, (syscall, fault))
    assert all(count > 0 for count in counts.values()), (output, counts)
    print(output, "parts", parts, "interruptions", counts, flush=True)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        write_source(root)
        for output in OUTPUTS:
            check_output(root, output)
    print("PASS: every interrupted multi-part run resumed to the uninterrupted output")


if __name__ == "__main__":
    main()
