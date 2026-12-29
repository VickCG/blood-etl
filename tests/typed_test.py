"""Test typed JSON and YAML plans, filtering and recovery."""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

import wide_data

RESUME_PAIRS = 32_768


def example_plan():
    columns = [dict(field=field, alias=alias, trim=True, required=True)
               for field, alias in (("name", "store"), ("price", "price"), ("active", "active"))]
    rules = [dict(kind=kind, casing=casing, fallback=None, equals=equals)
             for kind, casing, equals in (("string", "upper", None), ("float", "keep", None),
                                          ("boolean", "keep", "true"))]
    plan = dict(version=2, input="stores.csv", directory="out", format="csv",
                output="jsonl", columns=columns)
    return dict(plan=plan, header=True, rules=rules)


def check_yaml(exe, root):
    example = (Path(__file__).resolve().parents[1] / "examples/typed-stores/plan.yaml").read_text()
    config = root / "plan.yaml"

    def validate(text, code):
        config.write_text(text)
        proc = subprocess.run([exe, "validate", config], cwd=root, capture_output=True, timeout=30)
        assert proc.returncode == code, (proc.returncode, proc.stderr, text[:200])

    validate(example, 0)
    validate(json.dumps(example_plan()), 0)
    rejected = [example + "header: false\n", example + "---\nx: 1\n", example + "#" * 16384,
                example.replace("kind: string", "kind: &kind string"),
                example.replace("kind: string", "kind: !!str string"),
                example.replace("version: 2", "version: 2.0"),
                example.replace("trim: true", "trim: yes", 1), "- 1\n", ""]
    for text in rejected:
        validate(text, 2)
    config.write_text(example)


def test(root):
    exe = Path(sys.argv[1]).resolve()
    plan = example_plan()
    config = root / "plan.json"

    def run(code, action="run"):
        config.write_text(json.dumps(plan))
        proc = subprocess.run([exe, action, config], cwd=root, capture_output=True, timeout=30)
        assert proc.returncode == code, (proc.returncode, proc.stdout, proc.stderr)
        if code in (0, 3):
            return json.loads(proc.stdout)

    check_yaml(exe, root)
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
    native = subprocess.run([exe, "run", "plan.yaml"], cwd=root, capture_output=True, timeout=30)
    assert native.returncode == 3, native.stderr
    state = run(3)
    assert state == json.loads(native.stdout)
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
        for _ in range(RESUME_PAIRS):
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
    assert final["filtered"] == RESUME_PAIRS and final["rows"] == 2 * RESUME_PAIRS
    count = 0
    for i in range(final["parts"]):
        with (out / f"part-{i}.jsonl").open() as f:
            for line in f:
                assert json.loads(line) == dict(store=name.decode(), price=5, active=True)
                count += 1
    assert count == RESUME_PAIRS
    print("PASS: typed projection, YAML, reordered headers, defaults, filters and validation")


class Case:
    def __init__(self, exe, root):
        root.mkdir()
        self.exe = exe
        self.root = root
        self.src = root / "input.csv"
        self.out = root / "out"
        self.out.mkdir()

    def run(self, plan, code=0, action="run"):
        config = self.root / "plan.json"
        config.write_text(json.dumps(plan))
        proc = subprocess.run([self.exe, action, config], cwd=self.root, capture_output=True,
                              timeout=60)
        assert proc.returncode == code, (proc.returncode, proc.stdout, proc.stderr)
        if code in (0, 3) and action == "run":
            return json.loads(proc.stdout)

    def rows(self, state, prefix="part"):
        lines = []
        for index in range(state["parts"]):
            lines += (self.out / f"{prefix}-{index}.jsonl").read_text().splitlines()
        return lines

    def files(self):
        return {path.name: path.read_bytes() for path in self.out.iterdir()}


def string_columns(*fields):
    columns = [dict(field=f, alias=f, trim=False, required=False) for f in fields]
    rules = [dict(kind="string", casing="keep", fallback=None, equals=None) for _ in fields]
    return columns, rules


def typed_plan(columns, rules, source_columns=None, source_format="csv"):
    plan = dict(version=2, input="input.csv", directory="out", format=source_format,
                output="jsonl", columns=columns)
    document = dict(plan=plan, header=source_format == "csv", rules=rules)
    if source_columns is not None:
        document["source_columns"] = source_columns
    return document


def selection_plan(fields, source_columns):
    return typed_plan(*string_columns(*fields), source_columns)


def check_strict_header(exe, root):
    case = Case(exe, root)
    plan = typed_plan(*string_columns("b", "a"))
    for header in ("a,b,c", "a", "a,a", "a,B", "\ufeffa,b"):
        case.src.write_text(header + "\n1,2\n", encoding="utf-8")
        case.run(plan, 1)
        assert case.files() == {}, header
    case.src.write_text("a,b\n1,2\n")
    state = case.run(plan)
    assert case.rows(state) == ['{"b":"2","a":"1"}'], case.rows(state)


def check_positional_and_jsonl(exe, root):
    case = Case(exe, root)
    plan = typed_plan(*string_columns("a", "b"))
    plan["header"] = False
    case.src.write_text("1,2\n3\n")
    state = case.run(plan, 3)
    assert case.rows(state) == ['{"a":"1","b":"2"}']
    assert json.loads(case.rows(state, "reject")[0]) == dict(row=2, code="E_CSV", column=0)

    case = Case(exe, root.with_name(root.name + "-jsonl"))
    plan = typed_plan(*string_columns("a", "b"), source_format="jsonl")
    plan["rules"][0]["kind"] = "integer"
    case.src.write_text('{"a":0,"b":""}\n{"a":null,"b":null}\n{"a":1}\n')
    state = case.run(plan, 3)
    assert case.rows(state) == ['{"a":0,"b":""}', '{"a":null,"b":null}'], case.rows(state)
    assert json.loads(case.rows(state, "reject")[0]) == dict(row=3, code="E_MISSING", column=2)


def check_invalid_selection(exe, root):
    case = Case(exe, root)
    case.src.write_text("a,b,c\n1,2,3\n")
    valid = selection_plan(["c", "a"], ["a", "b", "c"])
    case.run(valid, action="validate")
    for names in ([], ["a", "b", "b", "c"], ["a", "b"], ["a", "", "c"], ["a", 1, "c"], "a,b,c",
                  None, ["a", "c"] + [f"n{i}" for i in range(511)]):
        case.run(dict(valid, source_columns=names), 2, "validate")
    case.run(dict(valid, header=False), 2, "validate")
    jsonl = dict(valid, header=False, plan=dict(valid["plan"], format="jsonl"))
    case.run(jsonl, 2, "validate")
    case.run(dict(valid, extra=1), 2, "validate")
    case.run(dict(valid, plan=dict(valid["plan"], version=1)), 2, "validate")
    for header in ("a,b", "a,b,c,d", "a,b,b", "a,b,d", "a,c,c", "\ufeffa,b,c"):
        case.src.write_text(header + "\n1,2,3\n", encoding="utf-8")
        case.run(valid, 1)
        assert case.files() == {}, header
    widest = [f"n{i}" for i in range(512)]
    case.src.write_text(",".join(widest) + "\n" + ",".join(widest) + "\n")
    state = case.run(selection_plan(["n511", "n0"], widest))
    assert case.rows(state) == ['{"n511":"n511","n0":"n0"}']


def check_wide_selection(exe, root):
    cases = [wide_data.Case(step=step, rows=400, flag_position=position, quoting=quoting)
             for step, position, quoting in ((1, "middle", "plain"), (2, "first", "quoted"),
                                             (100, "last", "embedded"), (1, "last", "embedded"))]
    for number, fixture in enumerate(cases):
        case = Case(exe, root.with_name(f"{root.name}-{number}"))
        wide_data.write_csv(case.src, fixture)
        state = case.run(wide_data.wide_plan(fixture, case.src, case.out))
        assert state["rows"] == 400 and state["rejected"] == 0, (fixture, state)
        lines = wide_data.output_lines(case.out, state["parts"])
        assert wide_data.compare(lines, wide_data.expected_records(fixture)) == "match", fixture


def check_shuffled_header(exe, root):
    case = Case(exe, root)
    names = list(wide_data.FIELDS)
    random.Random(7).shuffle(names)
    values = [f"value of {name}" for name in names]
    case.src.write_text(",".join(names) + "\n" + ",".join(values) + "\n")
    state = case.run(selection_plan(["c099", "c000", "c050"], list(wide_data.FIELDS)))
    expected = '{"c099":"value of c099","c000":"value of c000","c050":"value of c050"}'
    assert case.rows(state) == [expected], case.rows(state)


def check_selection_rows(exe, root):
    case = Case(exe, root)
    columns = [dict(field=f, alias=f, trim=False, required=f != "note")
               for f in ("flag", "count", "price", "note")]
    rules = [dict(kind=kind, casing="keep", fallback=None, equals=equals)
             for kind, equals in (("string", "1"), ("integer", None), ("decimal", "1.5"),
                                  ("string", None))]
    case.src.write_text('unused,note,price,count,flag\n'
                        '"two\r\nlines, ""quoted""",,1.5,0,1\n'
                        'x,kept,1.50,3,1\n'
                        'x,kept,1.5,oops,0\n'
                        'x,kept,1.5,7,1,extra\n'
                        'x,kept,1.5,7\n'
                        'x,kept,1.5,,1\n'
                        '"x"y,kept,1.5,7,1\n'
                        'x"y,kept,1.5,7,1\n'
                        'x,0,1.5,-0,1\n')
    plan = typed_plan(columns, rules, ["unused", "note", "price", "count", "flag"])
    state = case.run(plan, 3)
    assert state["rows"] == 9 and state["filtered"] == 1 and state["rejected"] == 6, state
    assert case.rows(state) == ['{"flag":"1","count":0,"price":1.5,"note":""}',
                                '{"flag":"1","count":0,"price":1.5,"note":"0"}'], case.rows(state)
    rejects = [(r["row"], r["code"], r["column"])
               for r in map(json.loads, case.rows(state, "reject"))]
    assert rejects == [(3, "E_CAST", 2), (4, "E_CSV", 0), (5, "E_CSV", 0), (6, "E_REQUIRED", 2),
                       (7, "E_CSV", 0), (8, "E_CSV", 0)], rejects


def check_selection_restart(exe, root):
    case = Case(exe, root)
    case.src.write_text("a,b,c\n1,2,3\n")
    plan = selection_plan(["c", "a"], ["a", "b", "c"])
    first = case.run(plan)
    before = case.files()
    assert case.run(plan) == first
    strict_columns, strict_rules = string_columns("a", "b", "c")
    changes = [dict(plan, source_columns=["b", "a", "c"]),
               selection_plan(["a", "c"], ["a", "b", "c"]),
               selection_plan(["c", "b"], ["a", "b", "c"]),
               typed_plan(strict_columns, strict_rules),
               dict(plan, plan=dict(plan["plan"], columns=[
                   dict(plan["plan"]["columns"][0], alias="renamed"), plan["plan"]["columns"][1]]))]
    for changed in changes:
        case.run(changed, 1)
        assert case.files() == before, changed
    assert case.run(plan) == first


def check_selection(exe, root):
    for check in (check_strict_header, check_positional_and_jsonl, check_invalid_selection,
                  check_wide_selection, check_shuffled_header, check_selection_rows,
                  check_selection_restart):
        check(exe, root / check.__name__)
    example = Path(__file__).resolve().parents[1] / "examples/wide-selection"
    case = Case(exe, root / "example")
    for name in ("plan.yaml", "orders.csv"):
        (case.root / name).write_bytes((example / name).read_bytes())
    proc = subprocess.run([exe, "run", "plan.yaml"], cwd=case.root, capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert case.rows(json.loads(proc.stdout)) == [
        '{"order":"1001","country":"NO","total":249.50,"status":"paid"}',
        '{"order":"1003","country":"VN","total":1000.00,"status":"paid"}'], case.files()
    print("PASS: strict headers, explicit selection, wide rows, rejects and restart refusal")


with tempfile.TemporaryDirectory() as tmp:
    test(Path(tmp))
    check_selection(Path(sys.argv[1]).resolve(), Path(tmp))
