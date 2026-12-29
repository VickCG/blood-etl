"""Export tables from synthetic Word documents and refuse the ones that would change values."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile
from xml.sax.saxutils import escape

BINARY = Path(sys.argv[1]).resolve()
NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
HEADER = ("order_id", "city", "amount")
ROWS = (("1001", "Đà Nẵng", "250.00"), ("1002", "Zürich", ""), ("1003", "A & <B>", "0"))
MANY_ROWS = 6000
KILL_ROWS = 60000


def paragraph(text):
    return f"<w:p><w:r><w:t xml:space='preserve'>{escape(text)}</w:t></w:r></w:p>" if text else "<w:p/>"


def cell(content):
    return f"<w:tc>{content}</w:tc>"


def table(rows):
    lines = ("".join(cell(paragraph(text)) for text in row) for row in rows)
    return "<w:tbl>" + "".join(f"<w:tr>{line}</w:tr>" for line in lines) + "</w:tbl>"


def document(body):
    return (f"<?xml version='1.0' encoding='UTF-8'?><w:document xmlns:w='{NAMESPACE}'>"
            f"<w:body>{body}</w:body></w:document>")


def styles():
    listed = ("<w:style w:styleId='ListNumber'><w:pPr><w:numPr><w:numId w:val='1'/></w:numPr>"
              "</w:pPr></w:style>")
    return f"<w:styles xmlns:w='{NAMESPACE}'>{listed}</w:styles>"


def write_docx(path, body, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        archive.writestr("word/document.xml", document(body))
        archive.writestr("word/styles.xml", styles())
    path.write_bytes(buffer.getvalue())


def run(root, arguments, code):
    result = subprocess.run([BINARY, *arguments], cwd=root, capture_output=True, timeout=120)
    assert result.returncode == code, (arguments, result.returncode, result.stderr)
    return json.loads(result.stdout) if code == 0 else result.stderr.decode()


def export(root, number="1", code=0, name="input.docx"):
    (root / "out").mkdir(exist_ok=True)
    return run(root, ["docx-export", name, "out", number], code)


def records(root, number=1):
    text = (root / "out" / f"table-{number}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def expected(rows):
    return [dict(zip(HEADER, row)) for row in rows]


def published(root):
    return sorted(path.name for path in (root / "out").iterdir())


def check_chosen_table(root):
    other = table([("name",), ("unused",)])
    write_docx(root / "input.docx", paragraph("Intro") + other + table([HEADER, *ROWS]))
    summary = export(root, "2")
    assert summary == {"table": 2, "tables": 2, "columns": 3, "rows": 3}, summary
    assert records(root, 2) == expected(ROWS)
    assert list(records(root, 2)[0]) == list(HEADER), "columns keep the document order"


def check_header_only_and_one_row(root):
    write_docx(root / "input.docx", table([HEADER]) + table([HEADER, ROWS[0]]))
    assert export(root, "1")["rows"] == 0
    assert records(root, 1) == []
    assert export(root, "2")["rows"] == 1
    assert records(root, 2) == expected(ROWS[:1])


def check_many_rows(root):
    rows = [(str(index), f"city {index}", "x" * 40) for index in range(MANY_ROWS)]
    write_docx(root / "input.docx", table([HEADER, *rows]))
    assert export(root)["rows"] == MANY_ROWS
    assert records(root) == expected(rows)
    assert (root / "out" / "table-1.jsonl").stat().st_size > 262_144, "crosses a flush"


def check_path_with_spaces(root):
    write_docx(root / "Báo cáo quý 3.docx", table([HEADER, *ROWS]))
    assert export(root, name="Báo cáo quý 3.docx")["rows"] == 3


def check_typed_pipeline(root):
    write_docx(root / "input.docx", table([HEADER, *ROWS]))
    export(root)
    column = {"trim": True, "required": False}
    rule = {"casing": "keep", "fallback": None, "equals": None}
    plan = {"plan": {"version": 2, "input": "out/table-1.jsonl", "directory": "typed",
                     "format": "jsonl", "output": "jsonl",
                     "columns": [{"field": name, "alias": name, **column} for name in HEADER]},
            "header": False,
            "rules": [{"kind": kind, **rule} for kind in ("integer", "string", "string")]}
    (root / "plan.json").write_text(json.dumps(plan))
    (root / "typed").mkdir()
    run(root, ["run", "plan.json"], 0)
    lines = (root / "typed" / "part-0.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["order_id"] for line in lines] == [1001, 1002, 1003]


def refusals():
    good = table([HEADER, *ROWS])
    plain = cell(paragraph("x"))
    broken = {
        "E_DOCX_MERGED": [cell("<w:tcPr><w:vMerge/></w:tcPr><w:p/>") + plain + plain,
                          cell("<w:tcPr><w:gridSpan w:val='2'/></w:tcPr><w:p/>") + plain],
        "E_DOCX_TRACKED": [cell("<w:p><w:ins><w:r><w:t>new</w:t></w:r></w:ins></w:p>") + plain + plain],
        "E_DOCX_CONTENT": [cell("<w:p><w:pPr><w:numPr><w:numId w:val='2'/></w:numPr></w:pPr></w:p>") + plain + plain,
                           cell("<w:p><w:r><w:drawing/></w:r></w:p>") + plain + plain,
                           cell("<w:p><w:pPr><w:pStyle w:val='ListNumber'/></w:pPr></w:p>") + plain + plain,
                           cell("<w:p><w:r><w:sym w:font='Wingdings' w:char='F0FC'/></w:r></w:p>") + plain + plain],
        "E_DOCX_NESTED": [cell(good) + plain + plain],
        "E_DOCX_SHAPE": [plain + plain],
    }
    for code, rows in broken.items():
        for row in rows:
            yield code, good.replace("</w:tbl>", f"<w:tr>{row}</w:tr></w:tbl>")
    yield "E_DOCX_HEADER", table([("id", "id"), ("1", "2")])
    yield "E_DOCX_HEADER", table([("id", ""), ("1", "2")])
    yield "E_DOCX_NO_TABLE", paragraph("only text")
    yield "E_DOCX_TOO_LARGE", table([("id",), ("y" * 1_100_000,)])


def check_refused_content(root):
    for code, body in refusals():
        write_docx(root / "input.docx", body)
        message = export(root, code=1)
        assert message.startswith(f"{code}: table 1 row "), (code, message)
        assert published(root) == [], (code, published(root))


def check_damaged_files(root):
    write_docx(root / "input.docx", table([HEADER, *ROWS]), zipfile.ZIP_STORED)
    valid = (root / "input.docx").read_bytes()
    changed = valid.replace(b"250.00", b"950.00")
    for damaged in (changed, valid[: len(valid) // 2], b"\xd0\xcf\x11\xe0 old .doc", b""):
        (root / "input.docx").write_bytes(damaged)
        assert export(root, code=1).startswith("E_DOCX_FILE"), damaged[:20]
        assert published(root) == []
    for body in ("<w:tbl><w:tr>", "<w:tbl></w:tr></w:tbl>"):
        write_docx(root / "input.docx", body)
        assert export(root, code=1).startswith("E_DOCX_FILE"), body


def check_replay_and_usage(root):
    write_docx(root / "input.docx", table([HEADER, *ROWS]))
    export(root)
    before = (root / "out" / "table-1.jsonl").read_bytes()
    write_docx(root / "input.docx", table([HEADER]))
    assert export(root, code=1).startswith("E_DOCX_EXISTS")
    assert (root / "out" / "table-1.jsonl").read_bytes() == before
    for number in ("0", "-1", "one", "1.5", "99999999"):
        assert export(root, number, code=2).startswith("E_CONNECTOR_CONFIG"), number


def check_killed_export(root):
    rows = [(str(index), "city", "1") for index in range(KILL_ROWS)]
    write_docx(root / "input.docx", table([HEADER, *rows]))
    (root / "out").mkdir()
    target = root / "out" / "table-1.jsonl"
    for delay in (0.02, 0.08, 0.2):
        process = subprocess.Popen([BINARY, "docx-export", "input.docx", "out", "1"], cwd=root,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(delay)
        process.kill()
        process.wait()
        assert not target.exists() or records(root) == expected(rows), "a partial file was published"
        target.unlink(missing_ok=True)
    assert export(root)["rows"] == KILL_ROWS


def main():
    failures = 0
    checks = (check_chosen_table, check_header_only_and_one_row, check_many_rows,
              check_path_with_spaces, check_typed_pipeline, check_refused_content,
              check_damaged_files, check_replay_and_usage, check_killed_export)
    for check in checks:
        with tempfile.TemporaryDirectory() as directory:
            try:
                check(Path(directory))
                print("PASS", check.__name__)
            except AssertionError as error:
                failures += 1
                print("FAIL", check.__name__, str(error)[:600])
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
