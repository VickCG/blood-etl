"""Opt-in candidate recovery: frozen parity vectors, the unchanged default and its limits.

recovery_vectors.json was produced by the reference rule over invented stores.
Pass the release executable as argv[1].
"""
import json
import sys
import tempfile
from pathlib import Path

from delivery_data import delivery_files, store
from processing_data import (MATCHING, applied, approve_period, build_period, decision,
                             empty_state, policy_text, process)

BINARY = Path(sys.argv[1]).resolve()
VECTORS = json.loads((Path(__file__).parent / "recovery_vectors.json").read_text("utf-8"))

DEFAULT_POLICY = policy_text(matching=True)
RECOVERY_POLICY = DEFAULT_POLICY.replace(
    MATCHING, MATCHING + f"  recovery: {VECTORS['version']}\n")
CROWD = 60
ALIAS_POLICY = RECOVERY_POLICY.replace('dchi: ""}', 'dchi: "", k: kiet}')


def rows_of(listed):
    return [store(entry["id"], name=entry["name"], address=entry["address"]) for entry in listed]


def filler(count=12):
    return [store(f"F{number:02}", name=f"Filler Cafe {number}",
                  address=f"{number} Other Avenue, Ward Two") for number in range(1, count + 1)]


def approved_state(root, rows):
    held = process(BINARY, build_period(root, "base-held", rows, matching=True))
    approval = [approve_period(held)]
    passed = process(BINARY, build_period(root, "base", rows, matching=True, decisions=approval))
    assert passed["quality"]["status"] == "pass", passed["quality"]
    return applied(empty_state(), passed)


def rematch(root, name, state, rows, policy, **options):
    attempt = build_period(root, name, rows, state=state, policy=policy, **options)
    return process(BINARY, attempt)


def outcomes(bundle):
    return sorted((entry["left"], entry["right"], entry["outcome"], tuple(entry["reasons"]))
                  for entry in bundle["streams"]["matches"])


def expected(*groups):
    return sorted((pair["left"], pair["right"], pair["outcome"], tuple(pair["reasons"]))
                  for group in groups for pair in VECTORS[group])


def scored(bundle):
    return [{name: value for name, value in entry.items()
             if name not in ("left_ref", "right_ref")} for entry in bundle["streams"]["matches"]]


def vector_state(root):
    return approved_state(root, rows_of(VECTORS["prior"]) + filler())


def check_default_policy_is_unchanged(root):
    state = vector_state(root)
    rows = rows_of(VECTORS["current"]) + filler()
    default = rematch(root, "default", state, rows, DEFAULT_POLICY)
    assert outcomes(default) == expected("default_pairs"), outcomes(default)
    recovered = rematch(root, "recovered", state, rows, RECOVERY_POLICY)
    keys = {(entry["left"], entry["right"]) for entry in scored(default)}
    kept = [entry for entry in scored(recovered) if (entry["left"], entry["right"]) in keys]
    assert kept == scored(default), "recovery changed a default candidate"


def check_recovery_matches_the_reference(root):
    state = vector_state(root)
    rows = rows_of(VECTORS["current"]) + filler()
    bundle = rematch(root, "recovered", state, rows, RECOVERY_POLICY)
    assert outcomes(bundle) == expected("default_pairs", "recovered_pairs"), outcomes(bundle)
    cases = {entry["subject"]: entry for entry in bundle["streams"]["review"]
             if entry["kind"] == "match"}
    for pair in VECTORS["recovered_pairs"]:
        case = cases[f"pair:{pair['left']}:{pair['right']}"]
        assert not case["blocking"], case
    reversed_state = approved_state(Path(tempfile.mkdtemp(dir=root)),
                                    (rows_of(VECTORS["prior"]) + filler())[::-1])
    backward = rematch(root, "backward", reversed_state, rows[::-1], RECOVERY_POLICY)
    assert scored(backward) == scored(bundle), "the order of rows changed a candidate"


def check_recovered_pairs_keep_human_decisions(root):
    state = vector_state(root)
    rows = rows_of(VECTORS["current"]) + filler()
    first = rematch(root, "first", state, rows, RECOVERY_POLICY)
    pair = VECTORS["recovered_pairs"][0]
    subject = f"pair:{pair['left']}:{pair['right']}"
    found = next(entry for entry in first["streams"]["matches"] if entry["subject"] == subject)
    approval = [decision(subject, found["fingerprint"])]
    decided = rematch(root, "decided", state, rows, RECOVERY_POLICY, decisions=approval)
    again = next(entry for entry in decided["streams"]["matches"] if entry["subject"] == subject)
    assert again["outcome"] == "approved", again
    assert subject not in [entry["subject"] for entry in decided["streams"]["review"]]


def check_a_full_anchor_block_is_reported(root):
    market = "cho Stone Bridge, Ward Six"
    state = approved_state(root, [store("A01", name="Harbor Tea", address=market)] + filler())
    crowd = [store(f"C{number:03}", name=f"Tea {number:03}", address=market)
             for number in range(CROWD)]
    bundle = rematch(root, "crowd", state, crowd + filler(), RECOVERY_POLICY)
    reported = [entry["subject"] for entry in bundle["streams"]["review"]
                if entry["reasons"] == ["OVERSIZED_BLOCK"]]
    assert "block:anchor:stone bridge:tea" in reported, reported
    assert bundle["quality"]["matching"]["oversized_blocks"] == len(reported)
    assert not [entry for entry in bundle["streams"]["matches"]
                if "RECOVERED_CANDIDATE" in entry["reasons"]]


def check_a_listed_abbreviation_reaches_the_anchor(root):
    prior = [store("A01", name="Mây Trắng Coffee", address="12 kiệt Hoa Sữa, Phường Hai"),
             store("A02", name="Trà Lành", address="30 kiệt Giếng Ngọc, Phường Ba")]
    moved = [store("B01", name="Coffee Mây Trắng", address="ngách 4 k. Hoa Sữa, Phường Bảy"),
             store("B02", name="Phở Gió", address="ngách 6 k. Giếng Ngọc, Phường Tám")]
    state = approved_state(root, prior + filler())
    plain = rematch(root, "plain", state, moved + filler(), RECOVERY_POLICY)
    assert outcomes(plain) == [], outcomes(plain)
    listed = rematch(root, "listed", state, moved + filler(), ALIAS_POLICY)
    assert outcomes(listed) == [("A01", "B01", "review", ("RECOVERED_CANDIDATE",))], outcomes(listed)


def check_duplicate_rows_and_a_rebuild_change_nothing(root):
    state = vector_state(root)
    rows = rows_of(VECTORS["current"]) + filler()
    once = rematch(root, "once", state, rows, RECOVERY_POLICY)
    repeated = rematch(root, "repeated", state, rows + rows[:2], RECOVERY_POLICY)
    assert outcomes(repeated) == outcomes(once), outcomes(repeated)

    attempt = build_period(root, "rebuilt", rows, state=state, policy=RECOVERY_POLICY)
    first = process(BINARY, attempt)
    files = delivery_files(attempt)
    (attempt.directory / "delivery" / "manifest.json").unlink()
    assert process(BINARY, attempt) == first and delivery_files(attempt) == files, "a rebuild differs"


CHECKS = [check_default_policy_is_unchanged, check_recovery_matches_the_reference,
          check_recovered_pairs_keep_human_decisions, check_a_full_anchor_block_is_reported,
          check_a_listed_abbreviation_reaches_the_anchor,
          check_duplicate_rows_and_a_rebuild_change_nothing]


def main():
    for check in CHECKS:
        with tempfile.TemporaryDirectory() as work:
            check(Path(work))
        print(f"ok {check.__name__}", flush=True)


if __name__ == "__main__":
    main()
