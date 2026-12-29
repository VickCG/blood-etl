"""Preview, progress and failure hints of the command line.

Linux. Pass the release executable as argv[1].
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

BINARY = Path(sys.argv[1]).resolve()
SECRET = "row-secret-4711"
SAMPLE_ROWS = 10
INPUT_LIMIT = 4 * 1024 * 1024
DISPLAY_LIMIT = 64 * 1024


def run(root, *arguments, code=0):
    done = subprocess.run([BINARY, *arguments], cwd=root, capture_output=True, text=True,
                          timeout=300)
    assert done.returncode == code, (arguments, done.returncode, done.stdout, done.stderr)
    return done


def typed_plan(root, equals=None, output="jsonl", directory="out"):
    columns = [dict(field=f, alias=f, trim=True, required=True) for f in ("id", "name")]
    rules = [dict(kind="integer", casing="keep", fallback=None, equals=None),
             dict(kind="string", casing="keep", fallback=None, equals=equals)]
    plan = dict(version=2, input="input.csv", directory=directory, format="csv", output=output,
                columns=columns)
    write_plan(root, dict(plan=plan, header=True, rules=rules))


def string_plan(root, output="jsonl"):
    columns = [dict(field=f, alias=f, trim=False, required=True) for f in ("id", "name")]
    write_plan(root, dict(version=1, input="input.csv", directory="out", format="csv",
                          output=output, columns=columns))


def write_plan(root, plan):
    (root / "plan.json").write_text(json.dumps(plan))


def write_rows(root, rows, header="id,name\n"):
    with (root / "input.csv").open("w", encoding="utf-8") as stream:
        stream.write(header)
        stream.writelines(rows)


def preview(root, code=0):
    done = run(root, "preview", "plan.json", code=code)
    assert SECRET not in done.stderr, done.stderr
    return json.loads(done.stdout), done.stderr


def files(root):
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*"))


def check_small_preview_writes_nothing(root):
    typed_plan(root)
    write_rows(root, ["1, Hà Nội \n", f"{SECRET},x\n", "3,\n"])
    before = files(root)
    view, errors = preview(root, code=3)
    assert view == dict(
        complete=True, stopped_by="end_of_input", input_bytes=(root / "input.csv").stat().st_size,
        rows=3, filtered=0, rejected=2, sample=[dict(id=1, name="Hà Nội")],
        rejects=[dict(row=2, code="E_CAST", column=1), dict(row=3, code="E_REQUIRED", column=2)]), view
    assert SECRET not in json.dumps(view) and errors == "", errors
    assert files(root) == before


def check_sample_rows_bound(root):
    typed_plan(root)
    write_rows(root, [f"{number},n{number}\n" for number in range(1, 101)])
    view, errors = preview(root)
    assert view["stopped_by"] == "sample_rows" and not view["complete"], view
    assert [row["id"] for row in view["sample"]] == list(range(1, SAMPLE_ROWS + 1))
    assert view["rows"] == SAMPLE_ROWS and "not checked" in errors


def check_reject_list_bound(root):
    string_plan(root)
    write_rows(root, ["1,a\n"] + ["only-one-field\n"] * 30 + ["32,b\n"], header="")
    view, _ = preview(root, code=3)
    assert view["rejected"] == 30 and view["rows"] == 32, view
    assert view["rejects"] == [dict(row=number) for number in range(2, 12)], view["rejects"]
    assert view["sample"] == [dict(id="1", name="a"), dict(id="32", name="b")]


def check_input_bytes_bound(root):
    typed_plan(root, equals="never")
    write_rows(root, (f"{number},{'n' * 1000}\n" for number in range(1, 8001)))
    view, errors = preview(root)
    assert view["stopped_by"] == "input_bytes" and view["sample"] == [], view["stopped_by"]
    assert INPUT_LIMIT <= view["input_bytes"] < INPUT_LIMIT + 2000, view["input_bytes"]
    assert view["filtered"] == view["rows"] < 8000 and "not checked" in errors


def check_display_bytes_bound(root):
    typed_plan(root)
    write_rows(root, (f"{number},{'n' * 30_000}\n" for number in range(1, 6)))
    done = run(root, "preview", "plan.json")
    view = json.loads(done.stdout)
    assert view["stopped_by"] == "display_bytes" and len(view["sample"]) == 2, view["stopped_by"]
    assert len(done.stdout) < DISPLAY_LIMIT + 1000


def check_text_output_and_selection(root):
    string_plan(root, output="csv")
    write_rows(root, ['1,"two\nlines, ""quoted"""\n'], header="")
    view, _ = preview(root)
    assert view["sample"] == ['"1","two\nlines, ""quoted"""'], view["sample"]


def check_job_preview_touches_no_target(root):
    write_rows(root, ["1,a\n"])
    job = dict(version=3, source=dict(format="csv", path="input.csv", header=True),
               target=dict(type="sqlite", path="target.db", table="stores"), state="state",
               columns=dict(id=dict(type="integer"), name=dict()))
    write_plan(root, job)
    before = files(root)
    view, _ = preview(root)
    assert view["sample"] == [dict(id=1, name="a")] and files(root) == before, view
    write_plan(root, dict(version=3, target=dict(type="sqlite", path="t.db"), state="s",
                          streams={}))
    run(root, "preview", "plan.json", code=2)


def check_preview_refusals(root):
    typed_plan(root)
    write_rows(root, ["1,a\n"], header="id,other\n")
    run(root, "preview", "plan.json", code=1)
    write_rows(root, [], header="id,name\n")
    view, _ = preview(root)
    assert view["complete"] and view["rows"] == 0 and view["sample"] == []


def progress_lines(errors):
    lines = [line for line in errors.splitlines() if line.startswith("progress: ")]
    assert len(lines) == len(errors.splitlines()), errors
    return [dict(item.split("=") for item in line.split()[1:]) for line in lines]


def check_progress_keeps_stdout(root):
    typed_plan(root)
    write_rows(root, (f"{number},{'n' * 400}\n" for number in range(1, 100_001)))
    size = (root / "input.csv").stat().st_size
    (root / "out").mkdir()
    started = time.monotonic()
    done = run(root, "run", "plan.json", "--progress")
    elapsed = time.monotonic() - started
    reports = progress_lines(done.stderr)
    assert 1 <= len(reports) <= elapsed + 2, (len(reports), elapsed)
    assert reports[-1] == dict(processed=str(size), committed=str(size), total=str(size),
                               rows="100000", eta_seconds="0"), reports[-1]
    for report in reports:
        assert int(report["committed"]) <= int(report["processed"]) <= size, report
    again = run(root, "run", "plan.json")
    assert again.stdout == done.stdout and again.stderr == ""
    resumed = progress_lines(run(root, "run", "plan.json", "--progress").stderr)
    assert resumed[-1]["processed"] == str(size), resumed


def check_progress_of_empty_input(root):
    string_plan(root)
    (root / "input.csv").write_bytes(b"")
    (root / "out").mkdir()
    done = run(root, "run", "plan.json", "--progress")
    assert progress_lines(done.stderr) == [
        dict(processed="0", committed="0", total="0", rows="0", eta_seconds="0")]


def check_resume_reports_committed_bytes(root):
    typed_plan(root)
    write_rows(root, (f"{number},{'n' * 1000}\n" for number in range(1, 60_001)))
    (root / "out").mkdir()
    child = subprocess.Popen([BINARY, "run", "plan.json", "--progress"], cwd=root,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    manifest = root / "out/manifest.json"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and child.poll() is None:
        if manifest.exists() and json.loads(manifest.read_text())["parts"]:
            break
        time.sleep(0.001)
    child.kill()
    child.wait()
    committed = json.loads(manifest.read_text())
    assert not committed["complete"], "the run finished before it could be cancelled"
    reports = progress_lines(run(root, "run", "plan.json", "--progress").stderr)
    assert all(int(r["committed"]) >= committed["offset"] for r in reports), reports


def assert_failure(done, error, hint):
    lines = done.stderr.splitlines()
    assert lines[0].startswith(error) and lines[1].startswith(f"hint: {hint}"), lines
    assert done.stdout == "" and SECRET not in done.stderr


def check_hints(root):
    assert_failure(run(root, "validate", "missing.json", code=2), "E_PLAN", "the plan")
    typed_plan(root)
    write_rows(root, [f"1,{SECRET}\n"])
    assert_failure(run(root, "run", "plan.json", code=1), "E_PIPELINE", "a file")
    (root / "out").mkdir()
    run(root, "run", "plan.json")
    typed_plan(root, equals=SECRET)
    assert_failure(run(root, "run", "plan.json", code=1), "E_PIPELINE", "the input, plan")
    assert_failure(run(root, "inspect", "nowhere", code=1), "E_PIPELINE", "a file")


def check_usage_and_legacy(root):
    for arguments in ([], ["validate", "plan.json", "--progress"], ["preview"]):
        done = run(root, *arguments, code=2)
        assert "Usage:" in done.stderr, done.stderr
    (root / "input.jsonl").write_text('{"id":1,"name":"a"}\n')
    (root / "legacy").mkdir()
    assert json.loads(run(root, "run", "input.jsonl", "legacy").stdout)["rows"] == 1


def main():
    checks = [check_small_preview_writes_nothing, check_sample_rows_bound,
              check_reject_list_bound, check_input_bytes_bound, check_display_bytes_bound,
              check_text_output_and_selection, check_job_preview_touches_no_target,
              check_preview_refusals, check_progress_keeps_stdout, check_progress_of_empty_input,
              check_resume_reports_committed_bytes, check_hints, check_usage_and_legacy]
    with tempfile.TemporaryDirectory() as directory:
        for check in checks:
            root = Path(directory) / f"dir with space Hà Nội {check.__name__}"
            root.mkdir()
            check(root)
            print("ok", check.__name__, flush=True)
    print("PASS: bounded preview, progress on stderr and actionable failures")


if __name__ == "__main__":
    main()
