"""Version 2 store matching: suggestions, doubts, contests, decisions and blocking limits.

Pass the release executable as argv[1].
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

from delivery_data import store
from processing_data import applied, approve_period, build_period, decision, empty_state, process

BINARY = Path(sys.argv[1]).resolve()

HARBOR = "Sample Tea Harbor"
STREET = "12 Example Street, Ward One"


def branch(code, name=HARBOR, address=STREET, **edits):
    values = dict(lat="10.000", lng="106.000")
    values.update(edits)
    return store(code, name=name, address=address, **values)


def filler(count=3):
    return [store(f"F{number}", name=f"Filler Cafe {number}",
                  address=f"{number} Other Avenue, Ward Two", lat="10.500", lng="106.500")
            for number in range(1, count + 1)]


def approved_state(root, rows):
    """The consumer state after an approved first import that has matching enabled."""
    held = process(BINARY, build_period(root, "base-held", rows, matching=True))
    approval = [approve_period(held)]
    passed = process(BINARY, build_period(root, "base", rows, matching=True, decisions=approval))
    assert passed["quality"]["status"] == "pass", passed["quality"]
    return applied(empty_state(), passed)


def rematch(root, name, state, rows, **options):
    return process(BINARY, build_period(root, name, rows, state=state, matching=True, **options))


def pairs(bundle):
    return {(entry["left"], entry["right"]): entry for entry in bundle["streams"]["matches"]}


def match_cases(bundle):
    return {entry["subject"]: entry for entry in bundle["streams"]["review"]
            if entry["kind"] == "match"}


def pair_hash(left, right):
    evidence = ["street-1", left["store_name"], left["address"], right["store_name"],
                right["address"]]
    encoded = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def check_suggestion_is_advisory(root):
    state = approved_state(root, [branch("A01")] + filler())
    bundle = rematch(root, "p2", state, [branch("B01")] + filler())
    found = pairs(bundle)[("A01", "B01")]
    assert (found["outcome"], found["reasons"], found["score"]) == ("suggest", [], 1.0), found
    assert (found["name_score"], found["address_score"]) == (1.0, 1.0), found
    assert found["fingerprint"] == pair_hash(branch("A01"), branch("B01"))
    case = match_cases(bundle)["pair:A01:B01"]
    assert case["reasons"] == ["MATCH_SUGGESTED"] and not case["blocking"]
    assert bundle["quality"]["status"] == "pass", bundle["quality"]
    kinds = {entry["source_record_id"]: entry["kind"] for entry in bundle["streams"]["ready"]}
    assert kinds == {"A01": "unlist", "B01": "create"}, "a suggestion merged two keys"


def check_doubts_force_review(root):
    state = approved_state(root, [branch("A01")] + filler())
    cases = {
        "number": (branch("B01", address="14 Example Street, Ward One"),
                   "STREET_NUMBER_DIFFERS"),
        "unit": (branch("B01", address=STREET + ", Kiosk 3"), "DIFFERENT_UNIT"),
        "far": (branch("B01", lat="10.010"), "COORDINATES_FAR"),
    }
    for name, (row, reason) in cases.items():
        bundle = rematch(root, f"doubt-{name}", state, [row] + filler())
        found = pairs(bundle)[("A01", "B01")]
        assert found["outcome"] == "review" and reason in found["reasons"], (name, found)


def check_contests(root):
    state = approved_state(root, [branch("A01")] + filler())
    twins = rematch(root, "twins", state, [branch("B01"), branch("B02")] + filler())
    for found in pairs(twins).values():
        assert found["outcome"] == "review" and "CLOSE_SCORES" in found["reasons"], found
    assert len(pairs(twins)) == 2

    weaker = branch("B02", address="12 Example Street, Ward Nine District Far")
    uneven = rematch(root, "uneven", state, [weaker, branch("B01")] + filler())
    assert [entry["right"] for entry in uneven["streams"]["matches"]] == ["B01", "B02"]
    for found in pairs(uneven).values():
        assert found["outcome"] == "review" and "ONE_TO_MANY" in found["reasons"], found


def check_replaced_tenant_under_one_key(root):
    state = approved_state(root, [branch("A01")] + filler())
    replaced = [branch("A01", name="Night Market")] + filler()
    bundle = rematch(root, "replaced", state, replaced)
    assert bundle["quality"]["reasons"] == ["REVIEW_REQUIRED"], bundle["quality"]
    case = next(entry for entry in bundle["streams"]["review"] if entry["subject"] == "A01")
    assert case["reasons"] == ["REUSED_KEY_SUSPECT"] and case["blocking"], case
    renamed = [branch("A01", name="Sample Tea Harbor Two")] + filler()
    assert rematch(root, "renamed", state, renamed)["quality"]["status"] == "pass"
    unmatched = process(BINARY, build_period(root, "unmatched", replaced, state=state))
    assert unmatched["quality"]["status"] == "pass", "the rule belongs to the matching section"


def check_unrelated_stores_are_distinct(root):
    state = approved_state(root, [branch("A01")] + filler())
    other = branch("B01", name="Night Market Stall", address="700 Elsewhere Road, Ward Six")
    bundle = rematch(root, "apart", state, [other] + filler())
    assert not bundle["streams"]["matches"] and not match_cases(bundle)


def check_decisions_are_replayed(root):
    state = approved_state(root, [branch("A01")] + filler())
    rows = [branch("B01")] + filler()
    fingerprint = pair_hash(branch("A01"), branch("B01"))
    subject = "pair:A01:B01"
    verdicts = {
        "approve": ([decision(subject, fingerprint)], "approved", []),
        "reject": ([decision(subject, fingerprint, "reject")], "rejected", []),
        "both": ([decision(subject, fingerprint), decision(subject, fingerprint, "reject")],
                 "review", ["ESCALATED"]),
        "stale": ([decision(subject, "0" * 64)], "review", ["EVIDENCE_CHANGED"]),
    }
    for name, (decisions, outcome, reasons) in verdicts.items():
        bundle = rematch(root, f"decided-{name}", state, rows, decisions=decisions)
        found = pairs(bundle)[("A01", "B01")]
        assert (found["outcome"], found["reasons"]) == (outcome, reasons), (name, found)
        assert (subject in match_cases(bundle)) == (outcome == "review"), name


def check_blocking_limits(root):
    state = approved_state(root, [branch("A01")] + filler())
    crowd = [branch(f"C{number:02}", address=f"{number} Crowded Lane, Ward One")
             for number in range(100, 160)]
    bundle = rematch(root, "crowd", state, crowd + filler())
    assert bundle["quality"]["matching"] == {"unkeyed": 0, "oversized_blocks": 1}
    reasons = [entry["reasons"] for entry in bundle["streams"]["review"]
               if entry["kind"] == "coverage"]
    assert reasons == [["OVERSIZED_BLOCK"]], reasons
    assert not bundle["streams"]["matches"]

    nameless = branch("N01", name="茶", address="Unnumbered Road")
    unkeyed = rematch(root, "unkeyed", state, [nameless] + filler())
    assert unkeyed["quality"]["matching"] == {"unkeyed": 1, "oversized_blocks": 0}
    subjects = [entry["subject"] for entry in unkeyed["streams"]["review"]
                if entry["kind"] == "coverage"]
    assert subjects == ["unkeyed:N01"], subjects


def threshold_cases():
    """Name and address similarity around both thresholds, with the outcome of each."""
    street = "5 lotus road market"
    return {
        "suggest-below": ((4, 5, 5, 7), "review",
                          ("sample tea harbor north gate", "alpha bravo charlie delta ward one"),
                          ("sample tea harbor north", "alpha bravo charlie echo ward one")),
        "suggest-at": ((1, 1, 7, 12), "suggest",
                       (HARBOR, "alpha bravo charlie delta echo ward one"),
                       (HARBOR, "foxtrot golf hotel india juliett alpha bravo charlie delta echo "
                                "ward one")),
        "suggest-above": ((3, 5, 6, 7), "suggest",
                          ("sample tea harbor north gate", "alpha bravo charlie delta ward one"),
                          ("sample tea harbor", "alpha bravo charlie delta echo ward one")),
        "review-below": ((2, 3, 3, 10), None,
                         ("sample tea harbor", street + ", kilo lima mike"),
                         ("sample tea", street + ", november oscar papa quebec")),
        "review-rounds-below": ((0, 1, 3, 4), None,
                                ("morning stall", street),
                                ("sample tea", street + ", annex")),
        "review-above": ((4, 5, 2, 9), "review",
                         ("sample tea harbor north gate", "5 lotus road, kilo lima mike"),
                         ("sample tea harbor north", "5 lotus road, november oscar papa quebec")),
    }


def check_score_boundaries(root):
    for label, (fractions, outcome, left, right) in threshold_cases().items():
        names, name_union, words, word_union = fractions
        work = root / label
        work.mkdir()
        old = branch("A01", name=left[0], address=left[1])
        state = approved_state(work, [old] + filler())
        new = branch("B01", name=right[0], address=right[1])
        bundle = rematch(work, "next", state, [new] + filler())
        found = pairs(bundle).get(("A01", "B01"))
        if outcome is None:
            assert found is None, (label, found)
            continue
        score = 0.4 * (names / name_union) + 0.6 * (words / word_union)
        assert (found["outcome"], found["score"]) == (outcome, score), (label, found)
        parts = (names / name_union, words / word_union)
        assert (found["name_score"], found["address_score"]) == parts, (label, found)


def check_row_order_changes_nothing(root):
    state = approved_state(root, [branch("A01"), branch("A02")] + filler())
    rows = [branch("B01"), branch("B02"), branch("B03", address=STREET + ", Kiosk 3")] + filler()
    forward = rematch(root, "forward", state, rows)
    backward = rematch(root, "backward", state, rows[::-1])
    assert len(forward["streams"]["matches"]) == 6
    stable = lambda bundle: [
        {name: value for name, value in entry.items() if name not in ("left_ref", "right_ref")}
        for entry in bundle["streams"]["matches"]]
    assert stable(forward) == stable(backward)


CHECKS = [check_suggestion_is_advisory, check_doubts_force_review, check_contests,
          check_replaced_tenant_under_one_key, check_unrelated_stores_are_distinct,
          check_decisions_are_replayed,
          check_blocking_limits, check_score_boundaries, check_row_order_changes_nothing]


def main():
    for check in CHECKS:
        with tempfile.TemporaryDirectory() as work:
            check(Path(work))
        print(f"ok {check.__name__}", flush=True)


if __name__ == "__main__":
    main()
