"""Check zstd output against plain output, across parts, resume and tampering.

Linux with strace and the zstd command. Pass the release executable as argv[1].
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BINARY = Path(sys.argv[1]).resolve()
ROWS = 100_000
PADDING = "x" * 200


def source_lines():
    for index in range(ROWS):
        name = ['plain', '"quoted, name"', 'Hà Nội', 'back\\slash', ''][index % 5]
        yield f"{index},{name},{PADDING}{index}\n"


def make_plan(output, directory):
    columns = [dict(field=f, alias=f, trim=False, required=f == "name")
               for f in ("id", "name", "note")]
    return dict(version=1, input="input.csv", directory=directory, format="csv", output=output,
                columns=columns)


def run(root, plan, expected=3, prefix=()):
    (root / "plan.json").write_text(json.dumps(plan))
    command = [*prefix, str(BINARY), "run", "plan.json"]
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=120)
    assert expected is None or result.returncode == expected, (result.returncode, result.stderr)
    return result


def read_parts(root, directory, output):
    parts = sorted((root / directory).glob(f"part-*.{output}"),
                   key=lambda p: int(p.name.split("-")[1].split(".")[0]))
    if not output.endswith(".zst"):
        return len(parts), b"".join(p.read_bytes() for p in parts)
    command = ["zstd", "-dc", *map(str, parts)]
    return len(parts), subprocess.run(command, capture_output=True, check=True).stdout


def check_same_rows(root, output):
    plain = output[: -len(".zst")]
    for form in (plain, output):
        (root / form).mkdir()
        run(root, make_plan(form, form))
    count, expected = read_parts(root, plain, plain)
    packed_count, restored = read_parts(root, output, output)
    assert count > 1 and packed_count == count, (count, packed_count)
    assert restored == expected, output
    packed_bytes = sum(p.stat().st_size for p in (root / output).glob("part-*"))
    assert packed_bytes * 3 < len(expected), packed_bytes
    return expected


def check_resume(root, expected):
    plan = make_plan("jsonl.zst", "resumed")
    (root / "resumed").mkdir()
    kill = ["strace", "-f", "-qq", "-o", os.devnull, "-e", "trace=renameat",
            "-e", "inject=renameat:signal=KILL:when=4"]
    result = run(root, plan, expected=None, prefix=kill)
    assert result.returncode in (-9, 137), result.returncode
    run(root, plan)
    assert read_parts(root, "resumed", "jsonl.zst")[1] == expected


def check_tampering(root):
    part = root / "resumed" / "part-0.jsonl.zst"
    data = bytearray(part.read_bytes())
    data[len(data) // 2] ^= 1
    part.write_bytes(data)
    run(root, make_plan("jsonl.zst", "resumed"), expected=1)


def check_bad_output(root):
    for output in ("jsonl.gz", "zst", "csv.zstd"):
        (root / "plan.json").write_text(json.dumps(make_plan(output, "bad")))
        result = subprocess.run([str(BINARY), "validate", "plan.json"], cwd=root,
                                capture_output=True, timeout=30)
        assert result.returncode == 2, output


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        with (root / "input.csv").open("w", encoding="utf-8") as stream:
            stream.writelines(source_lines())
        expected = check_same_rows(root, "jsonl.zst")
        check_same_rows(root, "csv.zst")
        check_resume(root, expected)
        check_tampering(root)
        check_bad_output(root)
    print("PASS: zstd output matches plain output, resumes and detects tampering")


if __name__ == "__main__":
    main()
