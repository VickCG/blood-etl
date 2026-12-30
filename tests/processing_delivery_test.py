"""Version 2 processing: quality gate, comparison, review decisions and write intents.

Pass the release executable as argv[1].
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

from delivery_data import delivery_files, refused, run_engine, store
from processing_data import (applied, approve_period, build_period, cases, changes, decision,
                             empty_state, intents, process, read_processing)

BINARY = Path(sys.argv[1]).resolve()


def shop(number, **edits):
    values = dict(name=f"Sample Tea {number}", address=f"{number} Example Street, Ward One",
                  lat=f"10.{number:03}", lng=f"106.{number:03}")
    values.update(edits)
    return store(f"{number:03}", **values)


def first_import(root, name, rows, **options):
    """Run a first period, approve its missing baseline and return the approved state."""
    held = process(BINARY, build_period(root, f"{name}-held", rows, **options))
    assert held["quality"]["reasons"] == ["NO_BASELINE"], held["quality"]
    assert not held["streams"]["ready"]
    approval = [approve_period(held)]
    passed = process(BINARY, build_period(root, name, rows, decisions=approval, **options))
    assert passed["quality"]["status"] == "pass", passed["quality"]
    assert passed["quality"]["released"] == ["NO_BASELINE"]
    return applied(empty_state(), passed), passed


def business_hash(values):
    """The row hash a JavaScript consumer computes with JSON.stringify."""
    stable = [values["name"], values["address_line"], values["country_code"],
              values["longitude"], values["latitude"], None]
    encoded = json.dumps(stable, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def check_first_import(root):
    rows = [shop(1), shop(2), shop(3, lat="", lng=""), shop(10, lat="10.0100", lng="106.5000")]
    state, bundle = first_import(root, "p1", rows)
    found = intents(bundle)
    assert {key: entry["kind"] for key, entry in found.items()} == {
        "001": "create", "002": "create", "003": "create", "010": "create"}
    assert [entry["operation_id"] for entry in bundle["streams"]["ready"]] == [
        "op-000001", "op-000002", "op-000003", "op-000004"]
    values = found["001"]["values"]
    assert values["normalized_name"] == "sample tea 1" and values["listed"] is True
    assert values["location_origin"] == "observed" and values["is_location_hidden"] is False
    assert found["003"]["values"]["latitude"] is None
    for entry in found.values():
        assert entry["values"]["row_hash"] == business_hash(entry["values"]), entry
    assert found["001"]["expected"] == {"baseline_revision": None, "listed": None,
                                        "row_hash": None}
    assert len(state["stores"]) == 4


def second_period_rows():
    return [shop(1), shop(2, name="SAMPLE TEA 2"), shop(4, lat="", lng=""), shop(5),
            shop(6, address="6 Other Street, Ward One", lat="", lng="")]


def check_changes_between_periods(root):
    base = [shop(1), shop(2), shop(3), shop(4), shop(6)]
    state, _ = first_import(root, "c1", base)
    bundle = process(BINARY, build_period(root, "c2", second_period_rows(), state=state))
    assert bundle["quality"]["status"] == "pass", bundle["quality"]
    found = changes(bundle)
    assert {key: entry["classification"] for key, entry in found.items()} == {
        "002": "CHANGED", "003": "MISSING", "004": "CHANGED", "005": "ADDED", "006": "CHANGED"}
    assert found["002"]["formatting_only"] and found["002"]["changed_fields"] == ["name"]
    assert found["004"]["changed_fields"] == ["latitude", "longitude"]
    planned = intents(bundle)
    assert {key: entry["kind"] for key, entry in planned.items()} == {
        "002": "update", "003": "unlist", "004": "update", "005": "create", "006": "update"}
    assert planned["003"]["values"] == {"listed": False}
    assert planned["003"]["evidence"]["after"] is None
    kept = planned["004"]["values"]
    assert (kept["location_origin"], kept["is_location_hidden"]) == ("retained", False)
    moved = planned["006"]["values"]
    assert (moved["location_origin"], moved["is_location_hidden"]) == ("retained", True)
    assert moved["latitude"] is not None

    after = applied(state, bundle)
    assert after["stores"]["003"]["listed"] is False
    again = process(BINARY, build_period(root, "c3", second_period_rows(), state=after))
    assert not again["streams"]["ready"] and not again["streams"]["changes"]


def check_incomplete_coverage_holds(root):
    state, _ = first_import(root, "i1", [shop(1), shop(2)])
    attempt = build_period(root, "i2", [shop(1)], state=state, coverage="incomplete")
    bundle = process(BINARY, attempt)
    assert "INCOMPLETE_COVERAGE" in bundle["quality"]["reasons"], bundle["quality"]
    assert bundle["summary"]["operations"]["unlist"] == 0
    missing = changes(bundle)["002"]
    assert missing["reasons"] == ["INCOMPLETE_FEED"] and not missing["actionable"]
    approval = [approve_period(bundle)]
    retried = process(BINARY, build_period(root, "i3", [shop(1)], state=state,
                                           coverage="incomplete", decisions=approval))
    assert "INCOMPLETE_COVERAGE" in retried["quality"]["reasons"], "coverage was released"


def check_decline_boundary_and_release(root):
    state, _ = first_import(root, "d1", [shop(number) for number in range(1, 11)])
    edge = process(BINARY, build_period(root, "d2", [shop(n) for n in range(1, 9)], state=state))
    assert edge["quality"]["status"] == "pass", edge["quality"]
    assert edge["quality"]["metrics"]["decline"] == {"numerator": 2, "denominator": 10,
                                                    "basis_points": 2000}
    rows = [shop(number) for number in range(1, 8)]
    sharp = process(BINARY, build_period(root, "d3", rows, state=state))
    assert sharp["quality"]["reasons"] == ["SHARP_DECLINE"], sharp["quality"]
    assert sharp["summary"]["operations"]["unlist"] == 3 and not sharp["streams"]["ready"]

    approval = [approve_period(sharp)]
    released = process(BINARY, build_period(root, "d4", rows, state=state, decisions=approval))
    assert released["quality"]["released"] == ["SHARP_DECLINE"]
    assert len(released["streams"]["ready"]) == 3
    other = process(BINARY, build_period(root, "d5", rows[:-1], state=state, decisions=approval))
    assert other["quality"]["reasons"] == ["SHARP_DECLINE"], "an approval outlived its input"
    revoked = [dict(approval[0], revoked=True)]
    again = process(BINARY, build_period(root, "d6", rows, state=state, decisions=revoked))
    assert again["quality"]["reasons"] == ["SHARP_DECLINE"], "a revoked approval was used"


def check_reject_and_location_holds(root):
    state, _ = first_import(root, "r1", [shop(number) for number in range(1, 101)])
    rows = [shop(number) for number in range(1, 100)] + [shop(100, lat="200", lng="1")]
    edge = process(BINARY, build_period(root, "r2", rows, state=state), code=3)
    assert edge["quality"]["status"] == "pass", edge["quality"]
    rows[0] = shop(1, name="")
    over = process(BINARY, build_period(root, "r3", rows, state=state), code=3)
    assert over["quality"]["reasons"] == ["REJECT_RATE"], over["quality"]

    bare = [shop(number, lat="", lng="") for number in range(1, 101)]
    lost = process(BINARY, build_period(root, "r4", bare, state=state,
                                        thresholds=dict(min_gps_percent=60)))
    assert lost["quality"]["reasons"] == ["LOW_GPS_COVERAGE", "RUN_QUALITY"], lost["quality"]


def check_empty_periods(root):
    state, _ = first_import(root, "e1", [shop(1), shop(2)])
    refused = process(BINARY, build_period(root, "e2", [], state=state))
    assert refused["quality"]["reasons"] == ["EMPTY_INPUT", "SHARP_DECLINE", "RUN_QUALITY"]
    allowed = process(BINARY, build_period(root, "e3", [], state=state, allow_empty=True))
    assert allowed["quality"]["status"] == "pass", allowed["quality"]
    assert {entry["kind"] for entry in allowed["streams"]["ready"]} == {"unlist"}


def check_conflicts_are_never_released(root):
    state, _ = first_import(root, "k1", [shop(1), shop(2)])
    rows = [shop(1), shop(1, name="Another Name"), shop(2), shop(2)]
    held = process(BINARY, build_period(root, "k2", rows, state=state))
    assert held["quality"]["reasons"] == ["CONFLICTING_KEYS", "DUPLICATE_KEYS",
                                          "REVIEW_REQUIRED"], held["quality"]
    case = cases(held)["001"]
    assert case["actions"] == ["reject"] and case["reasons"] == ["SAME_KEY_CONFLICT"]
    assert [entry["classification"] for entry in held["streams"]["duplicates"]].count(
        "conflicting") == 1
    forced = [approve_period(held), decision("001", case["fingerprint"])]
    again = process(BINARY, build_period(root, "k3", rows, state=state, decisions=forced))
    assert again["quality"]["reasons"] == ["CONFLICTING_KEYS", "REVIEW_REQUIRED"]
    assert not again["streams"]["ready"]


def check_reused_key_review(root):
    state, _ = first_import(root, "u1", [shop(1), shop(2)])
    rows = [shop(1, name="Coffee Corner", address="99 Far Road, Ward Two"), shop(2)]
    held = process(BINARY, build_period(root, "u2", rows, state=state))
    assert held["quality"]["reasons"] == ["REVIEW_REQUIRED"], held["quality"]
    case = cases(held)["001"]
    assert case["reasons"] == ["REUSED_KEY_SUSPECT"] and case["blocking"]
    assert case["actions"] == ["approve", "reject"]
    assert held["summary"]["operations"] == {"create": 0, "update": 0, "unlist": 0}

    approve = [decision("001", case["fingerprint"])]
    passed = process(BINARY, build_period(root, "u3", rows, state=state, decisions=approve))
    assert passed["quality"]["status"] == "pass", passed["quality"]
    assert intents(passed)["001"]["decision_refs"] == [approve[0]["id"]]
    reject = [decision("001", case["fingerprint"], "reject")]
    refused = process(BINARY, build_period(root, "u4", rows, state=state, decisions=reject))
    assert refused["quality"]["status"] == "pass" and not refused["streams"]["ready"]
    assert refused["summary"]["held_keys"] == 1
    both = process(BINARY, build_period(root, "u5", rows, state=state,
                                        decisions=approve + reject))
    assert both["quality"]["reasons"] == ["REVIEW_REQUIRED"], "disagreeing verdicts passed"
    changed = [shop(1, name="Coffee Court", address="99 Far Road, Ward Two"), shop(2)]
    stale = process(BINARY, build_period(root, "u6", changed, state=state, decisions=approve))
    assert stale["quality"]["reasons"] == ["REVIEW_REQUIRED"], "stale evidence was approved"


def check_reopened_listing(root):
    state, _ = first_import(root, "o1", [shop(1), shop(2)], thresholds={})
    state["stores"]["002"].update(listed=False, status="closed")
    held = process(BINARY, build_period(root, "o2", [shop(1), shop(2)], state=state))
    case = cases(held)["002"]
    assert case["reasons"] == ["REOPENED_CLOSED_LISTING"], case
    approve = [decision("002", case["fingerprint"])]
    passed = process(BINARY, build_period(root, "o3", [shop(1), shop(2)], state=state,
                                          decisions=approve))
    values = intents(passed)["002"]["values"]
    assert (values["status"], values["listed"]) == ("closed", True)
    assert "RELISTED" in intents(passed)["002"]["reasons"]


def refuses(attempt, code):
    process_result = run_engine(BINARY, "bundle", attempt.job_path)
    assert process_result.returncode == 1, (process_result.returncode, process_result.stderr)
    assert process_result.stderr.startswith(code + b":"), process_result.stderr
    assert not (attempt.directory / "delivery" / "manifest.json").exists()


def check_refused_inputs(root):
    state, _ = first_import(root, "x1", [shop(1), shop(2)])
    foreign = [decision("001", "0" * 64, workspaceId="other")]
    refuses(build_period(root, "x2", [shop(1)], state=state, decisions=foreign),
            b"E_DECISION_SCOPE")
    broken = [dict(decision("001", "0" * 64), verdict="maybe")]
    refuses(build_period(root, "x3", [shop(1)], state=state, decisions=broken), b"E_DECISIONS")

    attempt = build_period(root, "x4", [shop(1)], state=state)
    attempt.job["baseline"]["revision"] += 1
    attempt.write_job(attempt.job)
    refuses(attempt, b"E_BASELINE")

    attempt = build_period(root, "x5", [shop(1)], state=state)
    path = attempt.directory / "input" / "baseline.jsonl"
    data = path.read_bytes() * 2
    path.write_bytes(data)
    attempt.job["baseline"].update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    attempt.write_job(attempt.job)
    refuses(attempt, b"E_BASELINE")


def check_replay_and_status(root):
    state, _ = first_import(root, "y1", [shop(1), shop(2)])
    attempt = build_period(root, "y2", [shop(1), shop(3)], state=state,
                           thresholds=dict(max_decline_percent=100))
    first = process(BINARY, attempt)
    files = delivery_files(attempt)
    assert process(BINARY, attempt) == first and delivery_files(attempt) == files
    status = run_engine(BINARY, "bundle-status", attempt.directory)
    assert json.loads(status.stdout)["state"] == "published", status.stdout
    checked = run_engine(BINARY, "bundle-check", attempt.job_path)
    assert json.loads(checked.stdout)["features"] == ["preview", "bundle"], checked.stdout
    development = run_engine(BINARY, "bundle", attempt.job_path, "--development")
    assert development.stderr.startswith(b"E_UNSUPPORTED:"), development.stderr

    (attempt.directory / "delivery" / "manifest.json").unlink()
    rebuilt = process(BINARY, attempt)
    assert rebuilt == first and delivery_files(attempt) == files, "a rebuild differs"
    assert read_processing(attempt) == first


def check_large_period(root):
    """More rows than one part and one sort run hold, then the same period again."""
    padding = "x" * 300
    rows = [shop(number, name=f"Sample Tea {number} {padding}") for number in range(6000)]
    state, bundle = first_import(root, "l1", rows)
    totals = {total["stream"]: total for total in bundle["summary"]["streams"]}
    assert totals["ready"]["parts"] >= 2 and totals["ready"]["rows"] == 6000
    kinds = {entry["kind"] for entry in bundle["streams"]["ready"]}
    assert kinds == {"create"}
    repeat = process(BINARY, build_period(root, "l2", rows[::-1], state=state))
    assert repeat["quality"]["status"] == "pass" and not repeat["streams"]["ready"]


def duplicate_report(bundle):
    fields = ("entity_key", "classification", "evidence_ref")
    return [{name: entry.get(name) for name in fields if name != "evidence_ref"}
            for entry in bundle["streams"]["duplicates"]]


def check_duplicates_across_sort_runs(root):
    """A repeated key at the two ends of a large period is found as in a small one."""
    padding = "x" * 300
    repeated = [shop(0, name="Sample Tea 0"), shop(1, name="Another Name")]
    small = [shop(number, name=f"Sample Tea {number}") for number in range(2)] + repeated
    large = [shop(number, name=f"Sample Tea {number}") for number in range(2)]
    large += [shop(number, name=f"Sample Tea {number} {padding}") for number in range(2, 6000)]
    control = process(BINARY, build_period(root, "q-small", small))
    bundle = process(BINARY, build_period(root, "q-large", large + repeated))
    assert bundle["quality"]["reasons"] == control["quality"]["reasons"], bundle["quality"]
    assert "CONFLICTING_KEYS" in bundle["quality"]["reasons"]
    assert duplicate_report(bundle) == duplicate_report(control)
    assert bundle["summary"]["comparison"]["duplicate_members"] == 4


def check_changed_job_is_refused(root):
    state, _ = first_import(root, "z1", [shop(1), shop(2)])
    attempt = build_period(root, "z2", [shop(1), shop(3)], state=state,
                           thresholds=dict(max_decline_percent=100))
    process(BINARY, attempt)
    files = delivery_files(attempt)
    attempt.job["coverage"] = "incomplete"
    attempt.write_job(attempt.job)
    changed = run_engine(BINARY, "bundle", attempt.job_path)
    assert changed.returncode == 1 and changed.stderr.startswith(b"E_"), changed.stderr
    assert delivery_files(attempt) == files, "a changed job rewrote a published delivery"


def check_review_overload(root):
    """More review cases than a person can work through hold the period for good."""
    rows = [shop(number, name=name) for number in range(10_001)
            for name in (f"Sample Tea {number}", f"Other Name {number}")]
    held = process(BINARY, build_period(root, "v1", rows))
    assert "REVIEW_OVERLOAD" in held["quality"]["reasons"], held["quality"]
    assert held["quality"]["review"]["blocking"] == 10_001 and not held["streams"]["ready"]
    again = process(BINARY, build_period(root, "v2", rows, decisions=[approve_period(held)]))
    assert "REVIEW_OVERLOAD" in again["quality"]["reasons"], "an overload was released"


def check_altered_counts_never_publish(root):
    """Saved counts that disagree with the rows on disk cannot become a delivery."""
    attempt = build_period(root, "c1", [shop(1), shop(2), shop(3, lat="north")])
    process(BINARY, attempt, code=3)
    checkpoint = attempt.directory / "producer-state" / "checkpoint.json"
    manifest = attempt.directory / "delivery" / "manifest.json"
    saved = json.loads(checkpoint.read_text())
    manifest.unlink()
    process(BINARY, attempt, code=3)
    for altered in (("input", "valid"), ("input", "rejected")):
        counts = {name: value + (name in altered) for name, value in saved["counts"].items()}
        checkpoint.write_text(json.dumps(dict(saved, counts=counts), separators=(",", ":")))
        manifest.unlink(missing_ok=True)
        refused(BINARY, attempt, "E_STATE")
        assert not manifest.exists(), "altered counts were published"


CHECKS = [check_first_import, check_changes_between_periods, check_incomplete_coverage_holds,
          check_decline_boundary_and_release, check_reject_and_location_holds,
          check_empty_periods, check_conflicts_are_never_released, check_reused_key_review,
          check_reopened_listing, check_refused_inputs, check_replay_and_status,
          check_large_period, check_duplicates_across_sort_runs, check_changed_job_is_refused,
          check_review_overload, check_altered_counts_never_publish]


def main():
    for check in CHECKS:
        with tempfile.TemporaryDirectory() as work:
            check(Path(work))
        print(f"ok {check.__name__}", flush=True)


if __name__ == "__main__":
    main()
