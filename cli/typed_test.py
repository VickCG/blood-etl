"""Test typed plans, optional YAML conversion, filtering and recovery."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from yaml_plan import compile_plan


def test(root):
    exe = Path(sys.argv[1]).resolve()
    plan = json.loads(compile_plan(Path(__file__).with_name("example.yaml").read_bytes()))
    config = root / "plan.json"

    def run(code, action="run"):
        config.write_text(json.dumps(plan))
        proc = subprocess.run([exe, action, config], cwd=root, capture_output=True, timeout=30)
        assert proc.returncode == code, (proc.returncode, proc.stdout, proc.stderr)
        if code in (0, 3):
            return json.loads(proc.stdout)

    for raw in [b"x: 1\nx: 2", b"x: &ref []", b"x: !foo abc", b"x: " + b"a" * 16384]:
        try:
            compile_plan(raw)
        except ValueError:
            continue
        raise AssertionError("unsafe YAML accepted")
    out = root / "out"
    out.mkdir()
    src = root / "stores.csv"
    src.write_text("active,price,name\ntrue,1.25, abc \nfalse,0,xyz\ntrue,no,secret\n")
    columns = plan["plan"]["columns"]
    for key in ("field", "alias"):
        original = columns[1][key]
        columns[1][key] = columns[0][key]
        run(2, "validate")
        columns[1][key] = original
    assert not list(out.iterdir())
    state = run(3)
    assert state == run(3) and state["filtered"] == state["rejected"] == 1, state
    assert json.loads((out / "part-0.jsonl").read_text()) == dict(store="ABC", price=1.25, active=True)
    assert json.loads((out / "reject-0.jsonl").read_text()) == dict(row=3, column=2, code="E_CAST")
    plan["rules"][0]["casing"] = "lower"
    run(1)
    plan["rules"][0]["casing"] = "bad"
    run(2, "validate")
    plan["rules"][0]["casing"] = "lower"
    plan["plan"]["directory"] = "json"
    out = root / "json"
    out.mkdir()
    src.write_text("price,price,name\n")
    run(1)
    assert not list(out.iterdir())
    plan["header"] = False
    plan["plan"]["format"] = "jsonl"
    plan["plan"]["columns"][0]["required"] = False
    plan["rules"][0]["fallback"] = "Missing"
    plan["rules"][1]["kind"] = "integer"
    plan["rules"][2]["equals"] = None
    src.write_text("\n".join(json.dumps(r) for r in [
        dict(price=9007199254740993, active=False),
        dict(name=None, price=0, active=True),
        dict(name="", price="-10", active="false"),
        dict(name="x", price="9223372036854775808", active=True),
        dict(name="x", price="1.5", active=True),
    ]))
    result = run(3)
    assert result["rejected"] == 2, result
    rows = [json.loads(s) for s in (out / "part-0.jsonl").read_text().splitlines()]
    assert rows == [dict(store="missing", price=9007199254740993, active=False),
                    dict(store=None, price=0, active=True),
                    dict(store="", price=-10, active=False)], rows
    plan["plan"].update(directory="restart", format="csv")
    plan["header"] = True
    plan["rules"][2]["equals"] = "true"
    out = root / "restart"
    out.mkdir()
    src.write_bytes(b"price,name,active\r\n")
    assert run(0)["rows"] == 0
    assert run(0)["complete"]
    plan["plan"]["directory"] = "partial"
    out = root / "partial"
    out.mkdir()
    name = b"a" * 1024
    with src.open("wb") as stream:
        stream.write(b"price,name,active\r\n")
        for _ in range(4096):
            stream.write(b"5," + name + b",true\r\n0,b,false\r\n")
    run(0, "validate")
    manifest = out / "manifest.json"
    with subprocess.Popen([exe, "run", config], cwd=root, stdout=subprocess.PIPE) as child:
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and child.poll() is None:
                if manifest.exists() and json.loads(manifest.read_text())["parts"]:
                    break
                time.sleep(0.001)
        finally:
            child.kill()
            child.wait()
    partial = json.loads(manifest.read_text())
    assert partial["parts"] > 0 and not partial["complete"] and partial["filtered"] > 0
    final = run(0)
    assert final == run(0)
    assert final["filtered"] == 4096 and final["rows"] == 8192
    count = 0
    for i in range(final["parts"]):
        with (out / f"part-{i}.jsonl").open() as f:
            for line in f:
                assert json.loads(line) == dict(store=name.decode(), price=5, active=True)
                count += 1
    assert count == 4096
    print("PASS: typed projection, YAML, reordered headers, defaults, filters and validation")


with tempfile.TemporaryDirectory() as tmp:
    test(Path(tmp))
