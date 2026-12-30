"""Contract tests of the file delivery commands. Pass the release executable as argv[1]."""
import json
import sys
import tempfile
import unicodedata
from pathlib import Path

from delivery_data import (HEADER, baseline_bytes, build_attempt, csv_bytes, delivery_files,
                           mapping, publish, read_bundle, refused, run_engine, sha256, store)

BINARY = Path(sys.argv[1]).resolve()
DECLINE_BEFORE, DECLINE_AFTER = 1250, 320
LARGE_ROWS = 12_000
RECORD_BYTES = 1_048_576
JOB_BYTES = 16_384
CROWD_ROWS = 20_000


def tiny_rows():
    return [store("001", "  Padded Name  "), store("002", address="12 Lý Quốc Sư, Hà Nội"),
            store("003", "   ")]


def candidate(code, name="Sample Tea", address="10 Example Street", **changes):
    value = dict(sourceRecordId=code, countryCode="VN", name=name, address=address)
    value.update(changes)
    return value


def check_tiny(root):
    attempt = build_attempt(root, "tiny", csv_bytes(tiny_rows()), mode="ingestion")
    result = publish(BINARY, attempt, code=3)
    assert result["counts"] == dict(input=3, valid=2, rejected=1, filtered=0, unlocated=2)
    bundle = read_bundle(attempt)
    first, second = bundle["streams"]["candidates"]
    assert first["row"] == 1 and first["evidenceRef"] == "fixture-1"
    assert first["candidate"] == candidate("001", "Padded Name")
    assert second["candidate"]["address"] == "12 Lý Quốc Sư, Hà Nội"
    assert second["keys"]["addressFolded"] == "12 ly quoc su, ha noi"
    assert bundle["streams"]["rejected"] == [
        dict(row=3, evidenceRef="fixture-3", code="E_REQUIRED", field="name")]
    assert bundle["streams"]["changes"] == [] and bundle["manifest"]["mode"] == "ingestion"

    before = delivery_files(attempt)
    assert publish(BINARY, attempt, code=3) == result
    assert delivery_files(attempt) == before

    twin = build_attempt(root / "again", "tiny", csv_bytes(tiny_rows()), mode="ingestion")
    publish(BINARY, twin, code=3)
    again = delivery_files(twin)
    stable = [name for name in before if name != "manifest.json"]
    assert all(before[name] == again[name] for name in stable), "a second run differs"


def check_refusals(root):
    source = csv_bytes(tiny_rows())
    attempt = build_attempt(root, "changed", source)
    (attempt.directory / "input" / "stores.csv").write_bytes(source[:-10])
    refused(BINARY, attempt, "E_INPUT_CHANGED")
    assert not (attempt.directory / "delivery").exists()

    attempt = build_attempt(root, "replan", source)
    (attempt.directory / "input" / "plan.json").write_text(json.dumps(mapping(rules_version="x")))
    refused(BINARY, attempt, "E_PLAN_DIGEST")

    attempt = build_attempt(root, "published", source)
    publish(BINARY, attempt, code=3)
    before = delivery_files(attempt)
    attempt.write_job(dict(attempt.job, coverage="incomplete"))
    refused(BINARY, attempt, "E_IDENTITY")
    assert delivery_files(attempt) == before

    attempt.write_job(attempt.job)
    part = attempt.directory / "delivery" / "candidates" / "part-000001.jsonl"
    part.write_bytes(part.read_bytes().replace(b"Padded", b"Padder"))
    refused(BINARY, attempt, "E_STATE")

    invalid = [dict(mode="other"), dict(baseline=dict(id="b", path="/etc/passwd", sha256="0" * 64)),
               dict(run_id="../x"), dict(extra=True), dict(sequence=0)]
    for number, change in enumerate(invalid):
        attempt = build_attempt(root, f"invalid{number}", source)
        attempt.write_job(dict(attempt.job, **change))
        refused(BINARY, attempt, "E_PLAN", exit_code=2)

    attempt = build_attempt(root, "nobaseline", source, baseline=[("a", candidate("001"))])
    (attempt.directory / "input" / "baseline.jsonl").unlink()
    refused(BINARY, attempt, "E_BASELINE")

    twice = [("a", candidate("001")), ("b", candidate("001"))]
    refused(BINARY, build_attempt(root, "badbaseline", source, baseline=twice), "E_BASELINE")


def check_schema(root):
    rows = [dict(store("001"), extra="x")]
    wide = csv_bytes(rows, header=[*HEADER, "extra"])
    refused(BINARY, build_attempt(root, "extra", wide), "E_SCHEMA")
    plan = mapping(extra_columns="ignore")
    publish(BINARY, build_attempt(root, "ignored", wide, plan=plan))
    for number, header in enumerate([b"store_code,country,store_name,address,lat\n",
                                     b"store_code,store_code,country,store_name,address,lat,lng\n",
                                     b""]):
        refused(BINARY, build_attempt(root, f"header{number}", header), "E_SCHEMA")
    bad_bytes = csv_bytes([store("001")]).replace(b"Sample", b"\xff\xfe")
    refused(BINARY, build_attempt(root, "utf8", bad_bytes), "E_SOURCE_ENCODING")
    long_row = csv_bytes([store("001", "n" * 1_100_000)])
    refused(BINARY, build_attempt(root, "oversized", long_row), "E_SOURCE")


def check_csv_positions(root):
    rows = [store("001", "Two\nlines"), store("002", lat="21.0", lng="105.850"),
            store("003", lat="0", lng="0"), store("004", lat="91", lng="1"),
            store("005", lat="10"), store("006", "n" * 2001), store("007", "n" * 2000),
            store("008", country="vn")]
    source = b"\xef\xbb\xbf" + csv_bytes(rows).replace(b"\n002", b"\r\n002")
    source += b'009,VN,"broken,10 Street,,\n'
    attempt = build_attempt(root, "positions", csv_bytes(rows))
    refused_source = build_attempt(root, "unterminated", source)
    refused(BINARY, refused_source, "E_SOURCE")
    publish(BINARY, attempt, code=3)
    bundle = read_bundle(attempt)
    rejected = {entry["row"]: (entry["code"], entry["field"])
                for entry in bundle["streams"]["rejected"]}
    assert rejected == {3: ("E_COORDINATE_ORIGIN", "latitude"),
                        4: ("E_COORDINATE_RANGE", "latitude"),
                        5: ("E_COORDINATE_PAIR", "longitude"),
                        6: ("E_TOO_LONG", "name"), 8: ("E_COUNTRY", "countryCode")}
    found = {entry["row"]: entry["candidate"] for entry in bundle["streams"]["candidates"]}
    assert found[1]["name"] == "Two\nlines"
    assert found[2]["latitude"] == 21 and found[2]["longitude"] == 105.85
    assert "latitude" not in found[1]

    marked = b"\xef\xbb\xbf" + csv_bytes([store("001")]).replace(b"\n", b"\r\n")
    publish(BINARY, build_attempt(root, "marked", marked))


def check_jsonl(root):
    plan = mapping(format="jsonl")
    fields = '"country":"VN","store_name":"A","address":"B"'
    lines = [
        '{"store_code":"001",' + fields + '}',
        '{"store_code":17,' + fields + ',"lat":"1.5","lng":2}',
        '{"store_code":9007199254740993,' + fields + '}',
        '{"store_code":1.0,' + fields + '}',
        '{"store_code":"a","store_code":"b",' + fields + '}',
        '{"store_code":"a","unknown":1,' + fields + '}',
        '[1]', 'not json',
        '{"store_code":"a",' + fields + ',"lat":null,"lng":null}',
        '{"store_code":null,' + fields + '}',
    ]
    source = "".join(line + "\n" for line in lines).encode()
    attempt = build_attempt(root, "jsonl", source, plan=plan)
    publish(BINARY, attempt, code=3)
    bundle = read_bundle(attempt)
    found = [(entry["row"], entry["candidate"]["sourceRecordId"])
             for entry in bundle["streams"]["candidates"]]
    assert found == [(1, "001"), (2, "17")]
    codes = [(entry["row"], entry["code"]) for entry in bundle["streams"]["rejected"]]
    assert codes == [(3, "E_TYPE"), (4, "E_TYPE"), (5, "E_DUPLICATE_KEY"),
                     (6, "E_EXTRA_FIELD"), (7, "E_OBJECT"), (8, "E_JSON"), (9, "E_TYPE"),
                     (10, "E_REQUIRED")]


def check_equivalence(root):
    rows = [store(f"{number:05}", f"Hồng Trà Đậm Đà {number}", f"{number} Đường Lê Lợi")
            for number in range(LARGE_ROWS)]
    present = [{key: value for key, value in row.items() if value} for row in rows]
    lines = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in present)
    jsonl = lines.encode()
    found = []
    for name, source, plan in [("equal-csv", csv_bytes(rows), mapping()),
                               ("equal-jsonl", jsonl, mapping(format="jsonl"))]:
        attempt = build_attempt(root, name, source, plan=plan)
        publish(BINARY, attempt)
        found.append(read_bundle(attempt)["streams"]["candidates"])
    assert found[0] == found[1]
    assert [entry["candidate"]["name"] for entry in found[0]] == [row["store_name"]
                                                                  for row in rows]


def check_crowded(root):
    rows = [store("same")] * CROWD_ROWS
    rows += [store(f"blank-{number}", "   ") for number in range(CROWD_ROWS)]
    attempt = build_attempt(root, "crowded", csv_bytes(rows))
    result = publish(BINARY, attempt, code=3)
    assert result["counts"]["valid"] == result["counts"]["rejected"] == CROWD_ROWS, result
    bundle = read_bundle(attempt)
    assert len(bundle["streams"]["duplicates"]) == CROWD_ROWS
    assert len(bundle["streams"]["rejected"]) == CROWD_ROWS
    assert bundle["summary"]["comparison"]["duplicate_keys"] == 1


def check_normalization(root):
    names = ["Tiệm Mẫu Số Một", "ĐẬM ĐÀ  Phố", "Quầy Thử Nghiệm", "Đường 3/2", "Ệ ẵ Ữ ợ"]
    rows = []
    for number, name in enumerate(names):
        rows.append(store(f"c{number}", unicodedata.normalize("NFC", name)))
        rows.append(store(f"d{number}", unicodedata.normalize("NFD", name)))
    attempt = build_attempt(root, "unicode", csv_bytes(rows))
    publish(BINARY, attempt)
    found = {entry["candidate"]["sourceRecordId"]: entry
             for entry in read_bundle(attempt)["streams"]["candidates"]}
    for number, name in enumerate(names):
        expected = " ".join(unicodedata.normalize("NFC", name).lower().split())
        folded = "".join(char for char in unicodedata.normalize("NFD", expected)
                         if not unicodedata.combining(char)).replace("đ", "d")
        for prefix in "cd":
            keys = found[f"{prefix}{number}"]["keys"]
            assert keys["name"] == expected and keys["nameFolded"] == folded, (name, keys)
    composed = found["d0"]["candidate"]["name"]
    assert composed == unicodedata.normalize("NFD", names[0]), "source text must stay as read"


def classify(bundle):
    return {entry["entityKey"]: entry for entry in bundle["streams"]["changes"]}


def baseline_of(bundle):
    return [(entry["evidenceRef"], entry["candidate"])
            for entry in bundle["streams"]["candidates"]]


def check_periods(root):
    first = [store("001", "Alpha", "1 First Street"), store("002", "Beta", "2 Second Street"),
             store("003", "Gamma", "3 Third Street"), store("004", "Delta", "4 Fourth Street",
                                                             lat="21", lng="105")]
    attempt = build_attempt(root, "period1", csv_bytes(first))
    publish(BINARY, attempt)
    one = read_bundle(attempt)
    assert one["quality"]["status"] == "hold" and one["quality"]["reasons"] == ["NO_BASELINE"]
    assert [entry["classification"] for entry in one["streams"]["changes"]] == ["ADDED"] * 4

    second = [store("001", "ALPHA", "1 First Street"), store("002", "Beta", "22 Second Street"),
              store("004", "Coffee House", "99 Other Road", lat="21", lng="105"),
              store("005", "Epsilon", "5 Fifth Street"), store("006", "Zeta", "6 Sixth Street"),
              store("006", "Zeta", "6 Sixth Street"), store("007", "Eta", "7 Seventh Street"),
              store("007", "Eta two", "7 Seventh Street")]
    attempt = build_attempt(root, "period2", csv_bytes(second), baseline=baseline_of(one),
                            sequence=2)
    publish(BINARY, attempt)
    two = read_bundle(attempt)
    changes = classify(two)
    kinds = {key: entry["classification"] for key, entry in changes.items()}
    assert kinds == {"001": "CHANGED", "002": "CHANGED", "003": "MISSING", "004": "CHANGED",
                     "005": "ADDED", "006": "ADDED", "007": "CONFLICT"}
    assert changes["001"]["formattingOnly"] and changes["001"]["changedFields"] == ["name"]
    assert changes["002"]["changedFields"] == ["address"] and changes["002"]["actionable"]
    assert changes["003"]["actionable"] and changes["003"]["after"] is None
    assert changes["004"]["needsReview"] and not changes["004"]["actionable"]
    assert changes["007"]["needsReview"] and not changes["007"]["actionable"]
    assert [case["reasons"] for case in two["streams"]["review"]] == [
        ["REUSED_KEY_SUSPECT"], ["SAME_KEY_CONFLICT"]]
    duplicates = [(entry["key"], entry["classification"])
                  for entry in two["streams"]["duplicates"]]
    assert duplicates == [("006", "first"), ("006", "exact"), ("007", "first"),
                          ("007", "conflicting")]
    comparison = two["summary"]["comparison"]
    assert comparison["unique_keys"] == 6 and comparison["conflict_keys"] == 1
    assert set(two["quality"]["reasons"]) == {"CONFLICTING_KEYS", "DUPLICATE_KEYS",
                                              "REVIEW_REQUIRED"}

    third = [store("001", "ALPHA", "1 First Street"), store("002", "Beta", "22 Second Street")]
    previous = [entry for entry in baseline_of(two)
                if entry[1]["sourceRecordId"] not in ("006", "007")]
    attempt = build_attempt(root, "period3", csv_bytes(third), baseline=previous,
                            coverage="incomplete", sequence=3)
    publish(BINARY, attempt)
    three = read_bundle(attempt)
    missing = classify(three)
    assert set(missing) == {"004", "005"}
    assert all(entry["classification"] == "MISSING" and not entry["actionable"]
               and entry["reasons"] == ["INCOMPLETE_FEED"] for entry in missing.values())
    assert three["summary"]["comparison"]["unchanged"] == 2
    assert "INCOMPLETE_COVERAGE" in three["quality"]["reasons"]


def check_decline(root):
    before = [(f"ref-{number}", candidate(f"{number:05}", address=f"{number} Street"))
              for number in range(DECLINE_BEFORE)]
    rows = [store(f"{number:05}", address=f"{number} Street") for number in range(DECLINE_AFTER)]
    attempt = build_attempt(root, "decline", csv_bytes(rows), baseline=before)
    publish(BINARY, attempt)
    bundle = read_bundle(attempt)
    assert bundle["quality"]["status"] == "hold"
    assert bundle["quality"]["reasons"] == ["SHARP_DECLINE"]
    assert bundle["quality"]["count_change"] == dict(
        previous=DECLINE_BEFORE, current=DECLINE_AFTER, decline_basis_points=7440)
    kinds = {entry["classification"] for entry in bundle["streams"]["changes"]}
    assert kinds == {"MISSING"}, "a missing listing is never a closure"

    empty = csv_bytes([])
    populated = before[:3]
    attempt = build_attempt(root, "empty", empty, baseline=populated)
    publish(BINARY, attempt)
    held = read_bundle(attempt)["quality"]
    assert held["status"] == "hold" and set(held["reasons"]) == {"EMPTY_INPUT", "SHARP_DECLINE"}
    attempt = build_attempt(root, "approved", empty, baseline=populated, allow_empty=True)
    publish(BINARY, attempt)
    assert read_bundle(attempt)["quality"]["status"] == "pass"

    strict = dict(max_decline_percent=20, max_reject_percent=10, min_gps_percent=50)
    attempt = build_attempt(root, "strict", csv_bytes(tiny_rows()), thresholds=strict)
    publish(BINARY, attempt, code=3)
    reasons = read_bundle(attempt)["quality"]["reasons"]
    assert reasons == ["NO_BASELINE", "REJECT_RATE", "LOW_GPS_COVERAGE"]


def large_rows():
    padding = "x" * 700
    rows = [store(f"{number:06}", f"Store {number} {padding}", f"{number} Long Street")
            for number in range(LARGE_ROWS)]
    rows.reverse()
    rows.append(store("000007", "Another name", "Another street"))
    return rows


def check_large(root):
    previous = [(f"old-{number}", candidate(f"{number:06}", "Old", f"{number} Long Street"))
                for number in range(0, LARGE_ROWS, 2)]
    attempt = build_attempt(root, "large", csv_bytes(large_rows()), baseline=previous)
    publish(BINARY, attempt)
    bundle = read_bundle(attempt)
    parts = {entry["stream"]: entry["parts"] for entry in bundle["summary"]["streams"]}
    assert parts["candidates"] >= 3, parts
    keys = [entry["entityKey"] for entry in bundle["streams"]["changes"]]
    assert keys == sorted(keys) and len(keys) == LARGE_ROWS
    comparison = bundle["summary"]["comparison"]
    assert comparison["added"] == LARGE_ROWS // 2 - 1 and comparison["conflict"] == 1
    assert comparison["changed"] == LARGE_ROWS // 2
    assert not (attempt.directory / "producer-state" / "sort").exists()


def check_commands(root):
    attempt = build_attempt(root, "commands", csv_bytes(tiny_rows()))
    status = run_engine(BINARY, "bundle-status", attempt.directory)
    assert json.loads(status.stdout)["state"] == "absent", status
    check = run_engine(BINARY, "bundle-check", attempt.job_path)
    assert check.returncode == 0 and json.loads(check.stdout)["valid"], check
    preview = run_engine(BINARY, "bundle-preview", attempt.job_path, 2)
    sample = json.loads(preview.stdout)
    assert sample["rows"] == 2 and len(sample["candidates"]) == 2, sample
    assert not (attempt.directory / "delivery").exists(), "check and preview write nothing"
    assert run_engine(BINARY, "bundle-preview", attempt.job_path, 21).returncode == 2
    publish(BINARY, attempt, code=3)
    published = json.loads(run_engine(BINARY, "bundle-status", attempt.directory).stdout)
    assert published["state"] == "published" and published["rows"] == 3, published
    manifest = (attempt.directory / "delivery" / "manifest.json").read_bytes()
    assert published["manifest_sha256"] == sha256(manifest)

    progress = build_attempt(root, "progress", csv_bytes(tiny_rows()))
    process = run_engine(BINARY, "bundle", progress.job_path, "--progress")
    assert process.returncode == 3 and b"progress: processed=" in process.stderr, process.stderr
    assert b"Padded" not in process.stderr, "rows must not reach the log"

    holder = build_attempt(root, "locked", csv_bytes(tiny_rows()))
    lock = ("flock", str(holder.directory))
    process = run_engine(BINARY, "bundle", holder.job_path, prefix=lock)
    assert process.returncode == 1 and process.stderr.startswith(b"E_LOCKED"), process.stderr
    running = run_engine(BINARY, "bundle-status", holder.directory, prefix=lock)
    assert json.loads(running.stdout)["state"] == "running", running


def row_of(size):
    plan = mapping(extra_columns="ignore")
    row = dict(store("001"), note="")
    header = [*HEADER, "note"]
    row["note"] = "n" * (size - len(csv_bytes([row], header=header).splitlines()[1]))
    source = csv_bytes([row], header=header)
    assert len(source.splitlines()[1]) == size
    return plan, source


def check_limits(root):
    for size in (RECORD_BYTES - 1, RECORD_BYTES):
        plan, source = row_of(size)
        publish(BINARY, build_attempt(root, f"record{size}", source, plan=plan))
    plan, source = row_of(RECORD_BYTES + 1)
    refused(BINARY, build_attempt(root, "over", source, plan=plan), "E_SOURCE")

    source = csv_bytes([store("001")])
    publish(BINARY, build_attempt(root, "prefix", source, evidence_prefix="p" * 128))
    refused(BINARY, build_attempt(root, "longprefix", source, evidence_prefix="p" * 129),
            "E_PLAN", exit_code=2)

    for extra, code in ((0, 0), (1, 2)):
        attempt = build_attempt(root, f"job{extra}", source)
        text = json.dumps(attempt.job)
        attempt.job_path.write_text(text + " " * (JOB_BYTES + extra - len(text)))
        assert run_engine(BINARY, "bundle", attempt.job_path).returncode == code, extra


def main():
    checks = [check_tiny, check_refusals, check_schema, check_csv_positions, check_jsonl,
              check_equivalence, check_crowded, check_normalization, check_periods,
              check_decline, check_large, check_limits, check_commands]
    for check in checks:
        with tempfile.TemporaryDirectory() as directory:
            check(Path(directory))
        print("ok", check.__name__, flush=True)
    print("PASS: file delivery contract")


if __name__ == "__main__":
    main()
