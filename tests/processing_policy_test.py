"""Version 2 quality, comparison and matching rules: refused values and threshold boundaries.

Pass the release executable as argv[1].
"""
import sys
import tempfile
from pathlib import Path

from delivery_data import run_engine, store
from processing_data import applied, approve_period, build_period, empty_state, policy_text, process

BINARY = Path(sys.argv[1]).resolve()


def shop(number, located=True):
    lat, lng = (f"10.{number:03}", f"106.{number:03}") if located else ("", "")
    return store(f"{number:03}", name=f"Sample Tea {number}",
                 address=f"{number} Example Street, Ward One", lat=lat, lng=lng)


def edit(text, old, new):
    changed = text.replace(old, new, 1)
    assert changed != text, old
    return changed


def refused_policies():
    full = policy_text(matching=True)
    return [
        (b"E_POLICY_VALUE: quality.max_decline_percent",
         edit(full, "max_decline_percent: 20", "max_decline_percent: 101")),
        (b"E_POLICY_TYPE: quality.max_reject_percent",
         edit(full, "max_reject_percent: 1", "max_reject_percent: -1")),
        (b"E_POLICY_UNKNOWN_FIELD: quality",
         edit(full, "quality:\n", "quality:\n  skip: true\n")),
        (b"E_POLICY_VALUE: comparison.key",
         edit(full, "key: sourceRecordId", "key: name")),
        (b"E_POLICY_VALUE: comparison.on_missing",
         edit(full, "on_missing: propose_unlist", "on_missing: delete")),
        (b"E_POLICY_VALUE: comparison.on_conflict",
         edit(full, "on_conflict: hold", "on_conflict: first_wins")),
        (b"E_POLICY_VALUE: comparison.fields",
         edit(full, "division]", "name]")),
        (b"E_POLICY_VALUE: matching.recovery",
         edit(full, "action: suggest_only", "action: suggest_only\n  recovery: unknown-1")),
        (b"E_POLICY_VALUE: matching.action",
         edit(full, "action: suggest_only", "action: merge")),
        (b"E_POLICY_VALUE: matching.name_weight_bp",
         edit(full, "name_weight_bp: 4000", "name_weight_bp: 5000")),
        (b"E_POLICY_VALUE: matching.review_bp",
         edit(full, "review_bp: 4500", "review_bp: 8000")),
    ]


def check_refused_policies(root):
    for index, (message, policy) in enumerate(refused_policies()):
        attempt = build_period(root, f"refused-{index}", [shop(1)], policy=policy)
        process_result = run_engine(BINARY, "bundle-check", attempt.job_path)
        first_line = process_result.stderr.split(b"\n")[0]
        assert (process_result.returncode, first_line) == (2, message), (index, first_line)


def first_reasons(root, name, rows, **thresholds):
    bundle = process(BINARY, build_period(root, name, rows, thresholds=thresholds))
    return bundle["quality"]["reasons"]


def check_first_import_thresholds(root):
    rows = [shop(1), shop(2), shop(3), shop(4, located=False), shop(5, located=False)]
    assert first_reasons(root, "gps-at", rows, min_gps_percent=60) == ["NO_BASELINE"]
    assert "LOW_GPS_COVERAGE" in first_reasons(root, "gps-under", rows, min_gps_percent=61)
    assert first_reasons(root, "size-at", rows, minimum_first_records=5) == ["NO_BASELINE"]
    assert first_reasons(root, "size-under", rows, minimum_first_records=6) == [
        "NO_BASELINE", "RUN_QUALITY"]


def approved_state(root, rows):
    held = process(BINARY, build_period(root, "base-held", rows))
    approval = [approve_period(held)]
    passed = process(BINARY, build_period(root, "base", rows, decisions=approval))
    return applied(empty_state(), passed)


def check_retained_boundary(root):
    state = approved_state(root, [shop(number) for number in range(1, 5)])
    lenient = dict(max_decline_percent=100)
    half = build_period(root, "half", [shop(1), shop(2)], state=state, thresholds=lenient)
    assert process(BINARY, half)["quality"]["status"] == "pass"
    under = build_period(root, "under", [shop(1)], state=state, thresholds=lenient)
    assert process(BINARY, under)["quality"]["reasons"] == ["RUN_QUALITY"]


def check_lost_coordinates(root):
    state = approved_state(root, [shop(1), shop(2)])
    bare = [shop(1, located=False), shop(2, located=False)]
    held = process(BINARY, build_period(root, "lost", bare, state=state))
    assert held["quality"]["reasons"] == ["RUN_QUALITY"], held["quality"]
    allowed = build_period(root, "accepted", bare, state=state,
                           thresholds=dict(hold_if_all_gps_lost=False))
    assert process(BINARY, allowed)["quality"]["status"] == "pass"


ADDRESS_WORDS_LIMIT = 64
FAR_METERS_LIMIT = 100_000


def word_list(count):
    return "[" + ", ".join(f"w{number}" for number in range(count)) + "]"


def word_map(count):
    return "{" + ", ".join(f'w{number}: ""' for number in range(count)) + "}"


def limit_policies(extra):
    """Each bounded matching value, set to its limit plus `extra`."""
    full = policy_text(matching=True)
    words = ADDRESS_WORDS_LIMIT + extra
    return {
        "unit_words": edit(full, "unit_words: [tang, lau, kiot, ki ot, kiosk, gian, quay, lo]",
                           f"unit_words: {word_list(words)}"),
        "abbreviations": edit(full,
                              'abbreviations: {p: phuong, q: quan, tp: thanh pho, dc: "", dchi: ""}',
                              f"abbreviations: {word_map(words)}"),
        "far_meters": edit(full, "far_meters: 500", f"far_meters: {FAR_METERS_LIMIT + extra}"),
    }


def check_limit_boundaries(root):
    for extra, expected in ((-1, 0), (0, 0), (1, 2)):
        for name, policy in limit_policies(extra).items():
            attempt = build_period(root, f"{name}-{extra + 1}", [shop(1)], policy=policy)
            process_result = run_engine(BINARY, "bundle-check", attempt.job_path)
            assert process_result.returncode == expected, (name, extra, process_result.stderr)
            if expected:
                assert process_result.stderr.startswith(b"E_POLICY_"), process_result.stderr


CHECKS = [check_refused_policies, check_limit_boundaries, check_first_import_thresholds, check_retained_boundary,
          check_lost_coordinates]


def main():
    for check in CHECKS:
        with tempfile.TemporaryDirectory() as work:
            check(Path(work))
        print(f"ok {check.__name__}", flush=True)


if __name__ == "__main__":
    main()
