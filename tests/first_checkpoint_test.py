"""Kill each command while it writes its first state file, then run it again.

Linux with strace. Pass the release executable as argv[1].
"""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()
KILL_AT_FIRST_RENAME = ["strace", "-f", "-qq", "-o", os.devnull, "-e", "trace=renameat",
                        "-e", "inject=renameat:signal=KILL:when=1"]
ROW = '{"id":1,"name":"a"}\n'


def run(root, arguments, prefix=()):
    return subprocess.run([*prefix, BINARY, *arguments], cwd=root, capture_output=True, timeout=60)


def prepare_legacy(root):
    (root / "input.jsonl").write_text(ROW)
    return ["run", "input.jsonl", "out"], "manifest.json"


def prepare_pipeline(root):
    (root / "input.jsonl").write_text(ROW)
    columns = [dict(field="name", alias="name", trim=True, required=True)]
    plan = dict(version=1, input="input.jsonl", directory="out", format="jsonl",
                output="jsonl", columns=columns)
    (root / "plan.json").write_text(json.dumps(plan))
    return ["run", "plan.json"], "manifest.json"


def prepare_export(root):
    connection = sqlite3.connect(root / "data.db")
    connection.execute("CREATE TABLE etl_rows(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    connection.execute("INSERT INTO etl_rows VALUES(1, ?)", (ROW.strip(),))
    connection.commit()
    connection.close()
    return ["sqlite-export", "data.db", "out"], "watermark.json"


def check_resume(root, prepare):
    arguments, state_name = prepare(root)
    out = root / "out"
    out.mkdir()
    killed = run(root, arguments, KILL_AT_FIRST_RENAME)
    assert killed.returncode == -signal.SIGKILL, (killed.returncode, killed.stderr)
    leftovers = [path.name for path in out.iterdir()]
    assert len(leftovers) == 1 and leftovers[0].startswith(f".{state_name}.blood-tmp-"), leftovers

    stranger = out / "notes.txt"
    stranger.touch()
    assert run(root, arguments).returncode == 1, "an unrelated file must still be refused"
    assert not (out / state_name).exists()
    stranger.unlink()

    resumed = run(root, arguments)
    assert resumed.returncode == 0, (resumed.returncode, resumed.stderr)
    assert json.loads((out / state_name).read_text())["parts"] == 1
    assert json.loads((out / "part-0.jsonl").read_text())["name"] == "a"


def main():
    failures = 0
    for prepare in (prepare_legacy, prepare_pipeline, prepare_export):
        with tempfile.TemporaryDirectory() as directory:
            try:
                check_resume(Path(directory), prepare)
                print("PASS", prepare.__name__)
            except AssertionError as error:
                failures += 1
                print("FAIL", prepare.__name__, error)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
