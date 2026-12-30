"""Version 2 administrative lookups: resolutions, determinism, refusals and limits.

Pass the release executable as argv[1].
"""
import json
import sys
import tempfile
from pathlib import Path

from delivery_data import publish, run_engine, store
from lookup_data import (ALIASES, CASES, DIVISIONS, LOOKUP_POLICY, build_lookup_attempt, former,
                         json_lines, ward)
from policy_data import read_policy_bundle

BINARY = Path(sys.argv[1]).resolve()
REFERENCE_LIMIT = 16_777_216


def rows_of(cases):
    return [store(name, address=address) for name, address, _ in cases]


def develop(attempt, code=0):
    attempt.flags = ("--development",)
    return publish(BINARY, attempt, code=code)


def divisions_of(attempt):
    candidates = read_policy_bundle(attempt)["streams"]["candidates"]
    return {entry["candidate"]["sourceRecordId"]: entry["division"] for entry in candidates}


def check_resolutions(root):
    attempt = build_lookup_attempt(root, "cases", rows_of(CASES))
    develop(attempt)
    found = divisions_of(attempt)
    wrong = {name: (found[name], wanted) for name, _, wanted in CASES if found[name] != wanted}
    assert not wrong, json.dumps(wrong, ensure_ascii=False, indent=1)


def check_order_and_country(root):
    attempt = build_lookup_attempt(root, "reversed", rows_of(CASES)[::-1])
    develop(attempt)
    found = divisions_of(attempt)
    assert found == {name: wanted for name, _, wanted in CASES}
    foreign = build_lookup_attempt(root, "foreign", [store("x", address=CASES[0][1],
                                                           country="TH")])
    develop(foreign)
    division = divisions_of(foreign)["x"]
    assert division["status"] == "unresolved" and division["code"] is None
    assert set(division["evidence"].values()) == {None}


def check_parts_do_not_change_results(root):
    padding = "Ngõ " + "9" * 500
    cases = [(f"{number}", f"{padding}, {CASES[number % len(CASES)][1]}") for number in range(4000)]
    attempt = build_lookup_attempt(root, "many", [store(name, address=text)
                                                  for name, text in cases])
    develop(attempt)
    assert read_policy_bundle(attempt)["summary"]["streams"][0]["parts"] >= 2
    found = divisions_of(attempt)
    for name, _ in cases:
        wanted = CASES[int(name) % len(CASES)][2]
        assert found[name]["code"] == wanted["code"], (name, found[name], wanted)


def check_revision_changes_only_the_split(root):
    changed = [dict(row, successorWardCodes=["20001"]) if row["code"] == "81101" else row
               for row in DIVISIONS]
    attempt = build_lookup_attempt(root, "revised", rows_of(CASES), divisions=json_lines(changed))
    develop(attempt)
    found = divisions_of(attempt)
    moved = [name for name, _, wanted in CASES if found[name] != wanted]
    assert moved == ["split"] and found["split"]["code"] == "20001", (moved, found["split"])


def refusal(attempt, name="bundle-check"):
    process = run_engine(BINARY, name, attempt.job_path)
    lines = process.stderr.decode().splitlines()
    return process.returncode, lines[0] if lines else ""


POLICY_REFUSALS = [
    ("table: divisions", "table: wards", "E_POLICY_UNKNOWN_SYMBOL: lookups[0].table"),
    ("aliases: aliases", "aliases: other", "E_POLICY_UNKNOWN_SYMBOL: lookups[0].aliases"),
    ("resolve_hierarchy", "geocode", "E_POLICY_UNKNOWN_SYMBOL: lookups[0].operation"),
    ("- from: address\n", "- from: later\n", "E_POLICY_UNKNOWN_SYMBOL: lookups[0].from"),
    ("into: division_codes", "into: name_key", "E_POLICY_CONFLICT: lookups[0].into"),
    ("into: division_codes", "into: address", "E_POLICY_CONFLICT: lookups[0].into"),
    ("country: VN", "country: vn", "E_POLICY_VALUE: lookups[0].country"),
    ("country: VN", "country: VN\n    path: ../x", "E_POLICY_UNKNOWN_FIELD: lookups[0]"),
    ('prefix: "tỉnh"', 'prefix: "Tỉnh"', "E_POLICY_VALUE: lookups[0].unit_types[0].prefix"),
    ("[5, 6]", "[6, 5]", "E_POLICY_VALUE: lookups[0].postal_code_digits"),
    ("level: city, kind: province", "level: region, kind: province",
     "E_POLICY_VALUE: lookups[0].unit_types[0].level"),
]


def check_policy_refusals(root):
    for number, (old, new, message) in enumerate(POLICY_REFUSALS):
        assert old in LOOKUP_POLICY, old
        attempt = build_lookup_attempt(root, f"policy-{number}", [store("1")],
                                       policy=LOOKUP_POLICY.replace(old, new, 1))
        assert refusal(attempt) == (2, message), (message, refusal(attempt))


def check_missing_tables(root):
    for number, (keep, message) in enumerate([
            ("aliases", "E_POLICY_TABLE: lookups[0].table"),
            ("divisions", "E_POLICY_TABLE: lookups[0].aliases")]):
        attempt = build_lookup_attempt(root, f"missing-{number}", [store("1")])
        attempt.job["references"] = [item for item in attempt.job["references"]
                                     if item["table"] == keep]
        attempt.write_job(attempt.job)
        assert refusal(attempt) == (2, message), (message, refusal(attempt))


def reference_cases():
    stray = former("ward", "81103", "Bến Lẻ", "ward", city="02", parent="811",
                   successors=["10001"])
    misplaced = former("ward", "81104", "Bến Lẻ", "ward", city="02", parent="81")
    return [
        ("E_REFERENCE_CONFLICT", dict(divisions=json_lines(DIVISIONS + [DIVISIONS[2]]))),
        ("E_REFERENCE_HIERARCHY", dict(divisions=json_lines(DIVISIONS + [stray]))),
        ("E_REFERENCE_HIERARCHY", dict(divisions=json_lines(DIVISIONS + [misplaced]))),
        ("E_REFERENCE_HIERARCHY",
         dict(divisions=json_lines(DIVISIONS + [ward("30001", "09", "Lạc")]))),
        ("E_REFERENCE_SCHEMA",
         dict(divisions=json_lines(DIVISIONS + [dict(DIVISIONS[2], note="x")]))),
        ("E_REFERENCE_SCHEMA", dict(divisions=b"not json\n")),
        ("E_REFERENCE_CONFLICT",
         dict(aliases=json_lines(ALIASES + [dict(cityCode="01", alias="Cồn Gió")]))),
        ("E_REFERENCE_CONFLICT", dict(aliases=json_lines(ALIASES + ALIASES))),
        ("E_REFERENCE_HIERARCHY", dict(aliases=json_lines([dict(cityCode="07", alias="Z")]))),
    ]


def check_reference_refusals(root):
    for number, (code, options) in enumerate(reference_cases()):
        attempt = build_lookup_attempt(root, f"reference-{number}", [store("1")], **options)
        status, line = refusal(attempt)
        assert status == 1 and line.startswith(f"{code}:"), (number, code, status, line)
        assert not (attempt.directory / "delivery").exists()


def check_reference_limit(root):
    base = json_lines(DIVISIONS)
    for name, size, wanted in [("at-limit", REFERENCE_LIMIT, 0),
                               ("over-limit", REFERENCE_LIMIT + 1, 1)]:
        padded = base + b"\n" * (size - len(base))
        attempt = build_lookup_attempt(root, name, [store("1")], divisions=padded)
        process = run_engine(BINARY, "bundle", attempt.job_path, "--development")
        assert process.returncode == wanted, (name, process.returncode, process.stderr)
        if wanted:
            assert process.stderr.startswith(b"E_REFERENCE_LIMIT:"), process.stderr


def check_changed_reference_is_refused(root):
    attempt = build_lookup_attempt(root, "changed", [store("1")])
    (attempt.directory / "input" / "divisions.jsonl").write_bytes(json_lines(DIVISIONS[:2]))
    process = run_engine(BINARY, "bundle", attempt.job_path, "--development")
    assert process.returncode == 1 and process.stderr.startswith(b"E_INPUT_CHANGED:")


def main():
    for check in (check_resolutions, check_order_and_country, check_parts_do_not_change_results,
                  check_revision_changes_only_the_split, check_policy_refusals,
                  check_missing_tables, check_reference_refusals, check_reference_limit,
                  check_changed_reference_is_refused):
        with tempfile.TemporaryDirectory() as directory:
            check(Path(directory))
        print("ok", check.__name__, flush=True)
    print("PASS: version 2 lookups")


if __name__ == "__main__":
    main()
