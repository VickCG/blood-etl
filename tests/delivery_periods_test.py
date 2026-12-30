"""Contract 1.0 over three synthetic store periods, and the gaps a later contract closes.

Pass the release executable as argv[1].
"""
import json
import sys
import tempfile
from pathlib import Path

from delivery_data import (baseline_bytes, build_attempt, csv_bytes, delivery_files, publish,
                           read_bundle, refused, sha256, store)
from store_periods_data import (PERIOD_1, PERIOD_2, V1_STAGES, V2_EXPECTED_WRITES, baseline_of,
                                candidate_of)

BINARY = Path(sys.argv[1]).resolve()


def build_stage(root, name, expected, **options):
    if expected["baseline"] is not None:
        options["baseline"] = baseline_of(*expected["baseline"])
    return build_attempt(root, name, csv_bytes(expected["rows"]),
                         coverage=expected["coverage"], **options)


def change_tuple(change):
    return (change["entityKey"], change["classification"], change["actionable"], change["reasons"])


def check_stage(root, name):
    expected = V1_STAGES[name]
    attempt = build_stage(root, name, expected)
    publish(BINARY, attempt)
    bundle = read_bundle(attempt)
    quality = bundle["quality"]
    assert (quality["status"], quality["reasons"]) == (expected["status"], expected["reasons"]), (
        name, quality)
    changes = [change_tuple(change) for change in bundle["streams"]["changes"]]
    assert changes == expected["changes"], (name, changes)
    assert bundle["summary"]["comparison"]["unchanged"] == expected["unchanged"], name
    assert not (attempt.directory / "delivery" / "ready").exists(), name


def check_moved_fields(root):
    attempt = build_stage(root, "moved", V1_STAGES["second-period"])
    publish(BINARY, attempt)
    moved = read_bundle(attempt)["streams"]["changes"][0]
    assert moved["changedFields"] == ["address", "latitude", "longitude"], moved
    assert not moved["formattingOnly"]


def check_baseline_cannot_carry_state(root):
    """Contract 1.0 has no place for retained location, visibility, listing or divisions."""
    members = dict(locationOrigin="retained", isLocationHidden=True, isListed=False,
                   wardId="00001")
    for name, value in members.items():
        entry = dict(ref="p1-001", candidate=candidate_of(PERIOD_1[0]), **{name: value})
        attempt = build_attempt(root, f"state-{name}", csv_bytes(PERIOD_2))
        data = json.dumps(entry).encode() + b"\n"
        attempt.job["baseline"] = dict(id="baseline-1", **attempt.add_file("baseline.jsonl", data))
        attempt.write_job(attempt.job)
        refused(BINARY, attempt, "E_BASELINE")


def check_returning_store_is_new(root):
    """A store that left the listed baseline and returns is indistinguishable from a new one."""
    listed = [row for row in PERIOD_1 if row["store_code"] != "003"]
    attempt = build_attempt(root, "returning", csv_bytes(PERIOD_1),
                            baseline=baseline_of("p2", listed))
    publish(BINARY, attempt)
    changes = read_bundle(attempt)["streams"]["changes"]
    assert [change_tuple(change) for change in changes] == [("003", "ADDED", True, [])], changes


def with_decisions(root, name, verdict):
    attempt = build_stage(root, name, V1_STAGES["conflicting-duplicate"])
    content = json.dumps(dict(subject="002", verdict=verdict)).encode() + b"\n"
    decisions = dict(version="decisions-1", **attempt.add_file("decisions.jsonl", content))
    attempt.job.update(run_id="run-decided", snapshot_id="snapshot-decided", decisions=decisions)
    attempt.write_job(attempt.job)
    publish(BINARY, attempt)
    return attempt


def check_decisions_change_no_verdict(root):
    approved = with_decisions(root, "approved", "approve")
    rejected = with_decisions(root, "rejected", "reject")
    first, second = delivery_files(approved), delivery_files(rejected)
    manifest = "manifest.json"
    assert {name: data for name, data in first.items() if name != manifest} == {
        name: data for name, data in second.items() if name != manifest}
    before, after = json.loads(first[manifest]), json.loads(second[manifest])
    differing = sorted(name for name in before if before[name] != after[name])
    assert differing == ["decisions_sha256", "job_sha256"], differing


def check_lost_coordinates_pass(root):
    """The reference holds a run that lost every coordinate. Contract 1.0 does not."""
    located = [store("001", lat="21.001", lng="105.801")]
    attempt = build_attempt(root, "gps", csv_bytes([store("001")]),
                            baseline=baseline_of("p1", located))
    publish(BINARY, attempt)
    assert read_bundle(attempt)["quality"]["reasons"] == []


def check_v2_writes_cover_the_stages():
    assert set(V2_EXPECTED_WRITES) - {"approved-first-import"} == set(V1_STAGES)
    for name, expected in V1_STAGES.items():
        if expected["status"] == "hold":
            assert V2_EXPECTED_WRITES[name] == [], name


def main():
    check_v2_writes_cover_the_stages()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name in V1_STAGES:
            check_stage(root, name)
            print("ok v1", name, flush=True)
        for check in (check_moved_fields, check_baseline_cannot_carry_state,
                      check_returning_store_is_new, check_decisions_change_no_verdict,
                      check_lost_coordinates_pass):
            check(root)
            print("ok", check.__name__, flush=True)
    print("PASS: contract 1.0 periods and gaps")


if __name__ == "__main__":
    main()
