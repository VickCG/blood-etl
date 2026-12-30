"""Job version 2: the YAML policy is checked and previewed, and nothing can be published yet.

Pass the release executable as argv[1].
"""
import json
import sys
import tempfile
import unicodedata
from pathlib import Path

from delivery_data import build_attempt, csv_bytes, run_engine, store
from policy_data import COLUMN_BLOCK, POLICY, SEARCH_STEPS, bound_file, build_policy_attempt
from search_key_data import SEARCH_KEY_CASES

BINARY = Path(sys.argv[1]).resolve()
POLICY_BYTES = 16_384
DERIVATIONS = 16
STEPS = 8
RULES_VERSION_BYTES = 128
DERIVED_NAME_BYTES = 63

ROWS = [
    store("001", "  H\u1ed3ng   Tr\u00e0  ", "12 L\u00fd Qu\u1ed1c S\u01b0, H\u00e0 N\u1ed9i",
          lat="21.0301", lng="105.849"),
    store("002", unicodedata.normalize("NFD", "\u0110\u1eadm \u0110\u00e0"),
          "Kiot 012,\u00a0T\u1ea7ng 2"),
    store("003", "   "),
    store("004", lat="0x10", lng="1"),
]


def command(name, attempt, *arguments):
    return run_engine(BINARY, name, attempt.job_path, *arguments)


def preview(attempt, rows=20):
    process = command("bundle-preview", attempt, rows)
    assert process.returncode == 0, (process.returncode, process.stderr)
    return json.loads(process.stdout)


def files_of(attempt):
    root = attempt.directory
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file()}


def expect_refusal(attempt, message, exit_code=2, name="bundle-check"):
    before = files_of(attempt)
    process = command(name, attempt)
    found = process.stderr.decode().splitlines()
    assert (process.returncode, found[0] if found else "") == (exit_code, message), (
        message, process.returncode, found)
    assert files_of(attempt) == before, "a refusal changed the attempt"


def check_parity_with_version_1(root):
    old = build_attempt(root, "old", csv_bytes(ROWS))
    new = build_policy_attempt(root, "new", ROWS)
    first, second = preview(old), preview(new)
    assert second["evaluation"] == "sample" and second["rows"] == first["rows"] == 4
    assert second["rejected"] == first["rejected"], second["rejected"]
    assert [entry["code"] for entry in second["rejected"]] == ["E_REQUIRED", "E_COORDINATE"]
    for before, after in zip(first["candidates"], second["candidates"]):
        assert after["candidate"] == before["candidate"]
        assert after["row"] == before["row"] and after["evidenceRef"] == before["evidenceRef"]
        keys = before["keys"]
        assert after["keys"] == dict(name_key=keys["name"], address_key=keys["address"],
                                     search_address=keys["addressFolded"])
    assert second["candidates"][1]["keys"]["search_address"] == "kiot 012, tang 2"


def check_search_keys(root):
    rows = [store(identifier, text) for identifier, text, _, _ in SEARCH_KEY_CASES]
    again = [store(identifier, key) for identifier, _, key, _ in SEARCH_KEY_CASES]
    policy = POLICY.replace("{from: address_key, into: search_address",
                            "{from: name_key, into: search_address")
    for name, source in [("keys", rows), ("keys-again", again)]:
        attempt = build_policy_attempt(root, name, source, policy=policy)
        found = {entry["candidate"]["sourceRecordId"]: entry for entry in
                 preview(attempt)["candidates"]}
        for identifier, _, key, folded in SEARCH_KEY_CASES:
            keys = found[identifier]["keys"]
            assert (keys["name_key"], keys["search_address"]) == (key, folded), (
                name, identifier, keys)
    original = preview(build_policy_attempt(root, "labels", rows, policy=policy))["candidates"]
    assert original[0]["candidate"]["name"] == SEARCH_KEY_CASES[0][1], "a label was folded"
    blank = [store("blank", "  \t "), store("no-break-blank", address="\u00a0")]
    refused = preview(build_policy_attempt(root, "blank", blank))["rejected"]
    assert [(entry["code"], entry["field"]) for entry in refused] == [
        ("E_REQUIRED", "name"), ("E_REQUIRED", "address")], refused


def check_one_line_change(root):
    changed = POLICY.replace(f"into: name_key, steps: {SEARCH_STEPS}",
                             "into: name_key, steps: [trim, nfc_latin, collapse_whitespace]")
    assert changed != POLICY
    base = build_policy_attempt(root, "casing", ROWS)
    edited = build_policy_attempt(root, "casing-edited", ROWS, policy=changed,
                                  run_id="run-casing", snapshot_id="snapshot-casing")
    assert base.job["policy"]["sha256"] != edited.job["policy"]["sha256"]
    for before, after in zip(preview(base)["candidates"], preview(edited)["candidates"]):
        assert before["candidate"] == after["candidate"]
        differing = [name for name in before["keys"] if before["keys"][name] != after["keys"][name]]
        assert differing == ["name_key"], differing


def check_commands(root):
    attempt = build_policy_attempt(root, "commands", ROWS)
    process = command("bundle-check", attempt)
    assert process.returncode == 0, process.stderr
    report = json.loads(process.stdout)
    assert report == dict(valid=True, mode="comparison", input_bytes=attempt.job["input"]["bytes"],
                          features=["preview"], contract="2.0", rules_version="store-pilot-2")
    assert len(preview(attempt, 1)["candidates"]) == 1
    expect_refusal(attempt, "E_UNSUPPORTED: delivery refused", exit_code=1, name="bundle")
    assert not (attempt.directory / "delivery").exists()
    assert not (attempt.directory / "producer-state").exists()
    status = run_engine(BINARY, "bundle-status", attempt.directory)
    assert json.loads(status.stdout)["state"] == "absent"


def edit(old, new):
    changed = POLICY.replace(old, new, 1)
    assert changed != POLICY, old
    return changed


def policy_refusals():
    first = "  - {from: name, into: name_key, "
    return {
        "E_POLICY_UNKNOWN_FIELD: policy": POLICY + "include: other.yaml\n",
        "E_POLICY_UNKNOWN_FIELD: columns": edit("  name: store_name\n",
                                                "  name: store_name\n  phone: p\n"),
        "E_POLICY_UNKNOWN_FIELD: derive[0]": edit(first, "  - {when: x, from: name, into: k, "),
        "E_POLICY_REQUIRED: lookups": POLICY + "lookups: []\n",
        "E_POLICY_REQUIRED: quality.max_decline_percent":
            POLICY + "quality: {max_reject_percent: 1}\n",
        "E_POLICY_REQUIRED: matching.action": POLICY + "matching: {}\n",
        "E_POLICY_REQUIRED: quality": POLICY + "comparison: {}\n",
        "E_POLICY_VERSION: policy_version": edit("policy_version: 1", "policy_version: 2"),
        "E_POLICY_REQUIRED: derive": POLICY.split("derive:")[0],
        "E_POLICY_VALUE: rules_version": edit("store-pilot-2", '"two words"'),
        "E_POLICY_VALUE: format": edit("format: csv", "format: xml"),
        "E_POLICY_VALUE: extra_columns": edit("extra_columns: reject", "extra_columns: keep"),
        "E_POLICY_COLUMNS: columns": edit("  name: store_name\n", ""),
        "E_POLICY_UNKNOWN_SYMBOL: derive[0].from": edit("from: name,", "from: phone,"),
        "E_POLICY_UNKNOWN_SYMBOL: derive[1].from": edit("from: address,",
                                                        "from: search_address,"),
        "E_POLICY_UNKNOWN_SYMBOL: derive[0].steps[0]": edit("[trim,", "[shell,"),
        "E_POLICY_CONFLICT: derive[0].into": edit("into: name_key", "into: address"),
        "E_POLICY_CONFLICT: derive[1].into": edit("into: address_key", "into: name_key"),
        "E_POLICY_VALUE: derive[0].into": edit("into: name_key", "into: Name"),
        "E_POLICY_REQUIRED: derive[2].steps": edit("[fold_accents]", "[]"),
        "E_POLICY_TYPE: derive[2].steps": edit("[fold_accents]", "fold_accents"),
    }


def syntax_refusals():
    return [
        ("E_POLICY_DUPLICATE_KEY", edit("format: csv", "format: csv\nformat: jsonl")),
        ("E_POLICY_SYNTAX", edit("columns:\n", "columns: &named\n")),
        ("E_POLICY_SYNTAX", edit("format: csv", "format: !!str csv")),
        ("E_POLICY_SYNTAX", edit("format: csv", "format: 1.5")),
        ("E_POLICY_SYNTAX", POLICY + "---\npolicy_version: 1\n"),
        ("E_POLICY_SYNTAX", POLICY + "columns_copy: *named\n"),
        ("E_POLICY_SYNTAX", edit("format: csv", "format: [csv")),
        ("E_POLICY_UNKNOWN_FIELD", POLICY + "<<: {format: jsonl}\n"),
        ("E_POLICY_ENCODING", POLICY.encode() + b"# \xff\n"),
    ]


def check_policy_refusals(root):
    for index, (message, policy) in enumerate(policy_refusals().items()):
        expect_refusal(build_policy_attempt(root, f"policy-{index}", ROWS, policy=policy), message)
    for index, (code, policy) in enumerate(syntax_refusals()):
        attempt = build_policy_attempt(root, f"syntax-{index}", ROWS, policy=policy)
        process = command("bundle-check", attempt)
        assert process.returncode == 2 and process.stderr.startswith(code.encode() + b": "), (
            index, code, process.stderr)
        assert b"store_name" not in process.stderr, "a diagnostic repeats policy content"


def padded_policy(size):
    padding = size - len(POLICY.encode()) - 2
    return POLICY + "#" + "x" * padding + "\n"


def derivations(count):
    lines = [f"  - {{from: name, into: key_{index}, steps: [trim]}}\n" for index in range(count)]
    return POLICY.split("derive:")[0] + "derive:\n" + "".join(lines)


def step_list(count):
    return edit("[fold_accents]", "[" + ", ".join(["trim"] * count) + "]")


def check_name_limits(root):
    for name, limit, old, message in [
        ("rules", RULES_VERSION_BYTES, "store-pilot-2", "E_POLICY_VALUE: rules_version"),
        ("derived", DERIVED_NAME_BYTES, "search_address", "E_POLICY_VALUE: derive[2].into"),
    ]:
        for size in (limit - 1, limit, limit + 1):
            attempt = build_policy_attempt(root, f"{name}-{size}", ROWS,
                                           policy=edit(old, "a" * size))
            if size > limit:
                expect_refusal(attempt, message)
            else:
                assert command("bundle-check", attempt).returncode == 0, (name, size)


def check_limits(root):
    for name, policy, message in [
        ("bytes-below", padded_policy(POLICY_BYTES - 1), None),
        ("bytes-at", padded_policy(POLICY_BYTES), None),
        ("derive-below", derivations(DERIVATIONS - 1), None),
        ("derive-at", derivations(DERIVATIONS), None),
        ("derive-over", derivations(DERIVATIONS + 1), "E_POLICY_LIMIT: derive"),
        ("steps-below", step_list(STEPS - 1), None),
        ("steps-at", step_list(STEPS), None),
        ("steps-over", step_list(STEPS + 1), "E_POLICY_LIMIT: derive[2].steps"),
    ]:
        attempt = build_policy_attempt(root, name, ROWS, policy=policy)
        if message:
            expect_refusal(attempt, message)
        else:
            assert command("bundle-check", attempt).returncode == 0, name
    attempt = build_policy_attempt(root, "bytes-over", ROWS,
                                   policy=padded_policy(POLICY_BYTES + 1))
    expect_refusal(attempt, "E_PLAN: invalid delivery job")


def check_quoted_punctuation(root):
    header = ["store: code", "country", "name # label", "address, full", "lat", "lng"]
    block = "".join(f'  {field}: "{source}"\n' for field, source in zip(
        ["sourceRecordId", "countryCode", "name", "address", "latitude", "longitude"], header))
    source = (",".join(f'"{name}"' for name in header) + "\n007,VN,Sample,1 Road,,\n").encode()
    attempt = build_policy_attempt(root, "quoted", source=source,
                                   policy=edit(COLUMN_BLOCK, block))
    assert preview(attempt)["candidates"][0]["candidate"]["sourceRecordId"] == "007"


def check_numeric_notation(root):
    policy = edit("format: csv", "format: jsonl")
    for name in ["store_code", "store_name", "lat", "lng"]:
        field = dict(store_code="sourceRecordId", store_name="name", lat="latitude",
                     lng="longitude")[name]
        policy = policy.replace(f"  {field}: {name}\n", f"  {field}: {field}\n")
    policy = policy.replace("  countryCode: country\n", "  countryCode: countryCode\n")
    cases = [
        ('"007"', '"1e1"', None), ('"a"', "1e1", None), ('"b"', '"+1.5"', None),
        ('"c"', '".5"', None), ('17', '" 2 "', None), ('"d"', '"0x10"', "E_COORDINATE"),
        ('"e"', '"Infinity"', "E_COORDINATE"), ('"f"', '"NaN"', "E_COORDINATE"),
        ('"g"', '"10,5"', "E_COORDINATE"), ('"h"', "null", "E_TYPE"),
        ('1.0', "1", "E_TYPE"), ('9007199254740993', "1", "E_TYPE"),
    ]
    source = "".join(
        f'{{"sourceRecordId":{code},"countryCode":"VN","name":"N","address":"A",'
        f'"latitude":{value},"longitude":1}}\n' for code, value, _ in cases).encode()
    attempt = build_policy_attempt(root, "numbers", source=source, policy=policy,
                                   input_name="stores.jsonl")
    result = preview(attempt)
    refused = {entry["row"]: entry["code"] for entry in result["rejected"]}
    expected = {row: code for row, (_, _, code) in enumerate(cases, start=1) if code}
    assert refused == expected, (refused, expected)
    latitudes = [entry["candidate"]["latitude"] for entry in result["candidates"]]
    assert latitudes == [10, 10, 1.5, 0.5, 2], latitudes
    ids = [entry["candidate"]["sourceRecordId"] for entry in result["candidates"]]
    assert ids == ["007", "a", "b", "c", "17"], ids


def job_refusals(root):
    base = lambda name, **options: build_policy_attempt(root, name, ROWS, **options)
    attempt = base("member", thresholds={})
    expect_refusal(attempt, "E_PLAN: invalid delivery job")
    expect_refusal(base("contract", contract="2.1"), "E_PLAN: invalid delivery job")
    expect_refusal(base("future", version=3), "E_PLAN: invalid delivery job")

    attempt = base("table")
    attempt.job["references"] = [dict(table="brands", revision="r1",
                                      **bound_file(attempt, "brands.jsonl", b""))]
    attempt.write_job(attempt.job)
    expect_refusal(attempt, "E_PLAN: invalid delivery job")

    attempt = base("shared-path")
    attempt.job["decisions"] = dict(revision=1, **attempt.job["input"])
    attempt.write_job(attempt.job)
    expect_refusal(attempt, "E_PLAN: invalid delivery job")

    for name, member, code in [("policy-changed", "policy", "E_PLAN_DIGEST"),
                               ("input-changed", "input", "E_INPUT_CHANGED")]:
        attempt = base(name)
        attempt.job[member]["bytes"] += 1
        attempt.write_job(attempt.job)
        expect_refusal(attempt, f"{code}: delivery refused", exit_code=1)

    attempt = base("baseline-missing")
    attempt.job["baseline"] = dict(id="approved-1", revision=1, path="input/baseline.jsonl",
                                   bytes=0, sha256="0" * 64)
    attempt.write_job(attempt.job)
    expect_refusal(attempt, "E_BASELINE: delivery refused", exit_code=1)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for check in (check_parity_with_version_1, check_search_keys, check_one_line_change, check_commands,
                      check_policy_refusals, check_limits, check_name_limits,
                      check_quoted_punctuation,
                      check_numeric_notation, job_refusals):
            check(root)
            print("ok", check.__name__, flush=True)
    print("PASS: versioned policy check and preview")


if __name__ == "__main__":
    main()
