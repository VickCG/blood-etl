"""Synthetic three-period store snapshots and their hand-written expected results.

The expected values are written by hand. Do not regenerate them from the engine.
"""
from delivery_data import store

SAMPLE_A = store("001", "Sample A", "10 Example Road", lat="21.001", lng="105.801")
SAMPLE_B = store("002", "Sample B", "20 Example Road", lat="21.002", lng="105.802")
SAMPLE_B_MOVED = store("002", "Sample B", "22 Example Road")
SAMPLE_B_OTHER = store("002", "Sample B", "24 Example Road")
SAMPLE_C = store("003", "Sample C", "30 Example Road")
SAMPLE_D = store("004", "Sample D", "40 Example Road", lat="21.004", lng="105.804")

PERIOD_1 = [SAMPLE_A, SAMPLE_B, SAMPLE_C]
PERIOD_2 = [SAMPLE_A, SAMPLE_B_MOVED, SAMPLE_D]
EXACT_DUPLICATE = [*PERIOD_2, SAMPLE_B_MOVED]
CONFLICTING_DUPLICATE = [*PERIOD_2, SAMPLE_B_OTHER]

MOVED = ("002", "CHANGED", True, [])
GONE = ("003", "MISSING", True, [])
NEW = ("004", "ADDED", True, [])


def candidate_of(row):
    value = dict(sourceRecordId=row["store_code"], countryCode=row["country"],
                 name=row["store_name"], address=row["address"])
    if row["lat"]:
        value.update(latitude=float(row["lat"]), longitude=float(row["lng"]))
    return value


def baseline_of(period, rows):
    return [(f"{period}-{row['store_code']}", candidate_of(row)) for row in rows]


def stage(rows, baseline, status, reasons, changes, unchanged=0, coverage="complete"):
    return dict(rows=rows, baseline=baseline, status=status, reasons=reasons,
                changes=changes, unchanged=unchanged, coverage=coverage)


V1_STAGES = {
    "first-import": stage(
        PERIOD_1, None, "hold", ["NO_BASELINE"],
        [("001", "ADDED", True, []), ("002", "ADDED", True, []), ("003", "ADDED", True, [])]),
    "second-period": stage(
        PERIOD_2, ("p1", PERIOD_1), "pass", [], [MOVED, GONE, NEW], unchanged=1),
    "third-period": stage(PERIOD_2, ("p2", PERIOD_2), "pass", [], [], unchanged=3),
    "incomplete": stage(
        PERIOD_2, ("p1", PERIOD_1), "hold", ["INCOMPLETE_COVERAGE"],
        [MOVED, ("003", "MISSING", False, ["INCOMPLETE_FEED"]), NEW],
        unchanged=1, coverage="incomplete"),
    "exact-duplicate": stage(
        EXACT_DUPLICATE, ("p1", PERIOD_1), "hold", ["DUPLICATE_KEYS"],
        [MOVED, GONE, NEW], unchanged=1),
    "conflicting-duplicate": stage(
        CONFLICTING_DUPLICATE, ("p1", PERIOD_1), "hold",
        ["CONFLICTING_KEYS", "DUPLICATE_KEYS", "REVIEW_REQUIRED"],
        [("002", "CONFLICT", False, ["SAME_KEY_CONFLICT"]), GONE, NEW], unchanged=1),
}

V2_EXPECTED_WRITES = {
    "first-import": [],
    "approved-first-import": [("create", "001"), ("create", "002"), ("create", "003")],
    "second-period": [("update", "002"), ("unlist", "003"), ("create", "004")],
    "third-period": [],
    "incomplete": [],
    "exact-duplicate": [],
    "conflicting-duplicate": [],
}
