"""Check that the wide fixtures are deterministic and that the oracle catches wrong output."""
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import wide_data

SMALL = wide_data.Case(step=2, rows=40)


def encode(records):
    return [json.dumps(record, ensure_ascii=False).encode() for record in records]


def digest(write, case):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "input"
        write(path, case)
        return hashlib.sha256(path.read_bytes()).hexdigest()


class FixtureTest(unittest.TestCase):
    def test_same_case_gives_the_same_bytes(self):
        first = digest(wide_data.write_csv, SMALL)
        self.assertEqual(digest(wide_data.write_csv, SMALL), first)

    def test_each_step_keeps_the_expected_rows(self):
        for step, kept in wide_data.STEPS.items():
            records = wide_data.expected_records(wide_data.Case(step=step))
            ids = [int(record[wide_data.ID_FIELD]) for record in records]
            self.assertEqual(len(ids), kept)
            self.assertEqual(ids, list(range(step, 10_001, step)))

    def test_flag_moves_without_changing_names_or_values(self):
        for position, index in (("first", 0), ("middle", 50), ("last", 99)):
            case = wide_data.Case(rows=20, flag_position=position, quoting="embedded")
            names = wide_data.header(case)
            self.assertEqual(sorted(names), list(wide_data.FIELDS))
            self.assertEqual(names.index(wide_data.FLAG_FIELD), index)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "input.csv"
                wide_data.write_csv(path, case)
                with path.open(encoding="utf-8", newline="") as stream:
                    rows = list(csv.DictReader(stream))
            self.assertEqual(rows, list(wide_data.source_rows(case)))

    def test_quoting_styles_hold_the_same_values(self):
        plain = list(wide_data.source_rows(SMALL))
        quoted = list(wide_data.source_rows(SMALL._replace(quoting="quoted")))
        self.assertEqual(plain, quoted)

    def test_large_unused_value_sits_on_either_side(self):
        before = list(wide_data.jsonl_record(1, "before"))
        after = list(wide_data.jsonl_record(1, "after"))
        self.assertEqual(before, ["id", "value", "blob"])
        self.assertEqual(after, ["blob", "id", "value"])
        self.assertIn('\\"', json.dumps(wide_data.jsonl_record(1, "after")["blob"]))


class OracleTest(unittest.TestCase):
    def setUp(self):
        self.lines = encode(wide_data.expected_records(SMALL))

    def verdict(self, lines):
        return wide_data.compare(lines, wide_data.expected_records(SMALL))

    def test_correct_output_matches(self):
        self.assertEqual(self.verdict(self.lines), "match")

    def test_swapped_pair_is_caught(self):
        self.lines[3], self.lines[4] = self.lines[4], self.lines[3]
        self.assertEqual(self.verdict(self.lines), "row 4 differs")

    def test_missing_row_is_caught(self):
        self.assertEqual(self.verdict(self.lines[:-1]), "row 20 is missing")

    def test_duplicate_is_caught(self):
        self.assertEqual(self.verdict(self.lines + self.lines[-1:]), "row 21 is extra")

    def test_changed_digit_is_caught(self):
        record = json.loads(self.lines[0])
        record["c099"] = record["c099"][:-1] + ("1" if record["c099"][-1] != "1" else "2")
        self.assertEqual(self.verdict(encode([record]) + self.lines[1:]), "row 1 differs")

    def test_null_replaced_by_empty_text_is_caught(self):
        self.assertEqual(wide_data.compare([b'{"a":""}'], [dict(a=None)]), "row 1 differs")
        self.assertEqual(wide_data.compare([b'{"a":null}'], [dict(a="")]), "row 1 differs")

    def test_number_and_text_stay_distinct(self):
        self.assertEqual(wide_data.compare([b'{"a":5}'], [dict(a="5")]), "row 1 differs")
        exact = dict(a=wide_data.Number("1.50"))
        self.assertEqual(wide_data.compare([b'{"a":1.50}'], [exact]), "match")
        self.assertEqual(wide_data.compare([b'{"a":1.5}'], [exact]), "row 1 differs")

    def test_reordered_members_are_caught(self):
        record = dict(reversed(list(json.loads(self.lines[0]).items())))
        self.assertEqual(self.verdict(encode([record]) + self.lines[1:]), "row 1 differs")


if __name__ == "__main__":
    unittest.main()
