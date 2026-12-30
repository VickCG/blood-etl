"""Check that the benchmark suite generates only what the selected workloads need."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))

import suite_benchmark as suite

SIZE_MB = 1


class GenerateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def fresh_root(self, name):
        root = self.root / name
        root.mkdir()
        return root

    def test_writes_only_the_selected_source_and_digest(self):
        meta = suite.generate(self.root, SIZE_MB, ["b04-filter"])

        self.assertEqual(list(meta["expected"]), ["b04-filter"])
        self.assertTrue((self.root / "input.csv").exists())
        self.assertFalse((self.root / "input.jsonl").exists())

    def test_a_repeated_workload_is_digested_once(self):
        once = suite.generate(self.fresh_root("once"), SIZE_MB, ["b04-filter"])
        twice = suite.generate(self.fresh_root("twice"), SIZE_MB, ["b04-filter", "b04-filter"])

        self.assertEqual(twice, once)

    def test_later_workloads_keep_earlier_results_and_files(self):
        first = suite.generate(self.root, SIZE_MB, ["b04-filter"])
        csv_written = (self.root / "input.csv").stat().st_mtime_ns

        meta = suite.generate(self.root, SIZE_MB, ["b03-jsonl-jsonl", "b05-trim"])

        self.assertEqual(set(meta["expected"]), {"b03-jsonl-jsonl", "b04-filter", "b05-trim"})
        self.assertEqual(meta["expected"]["b04-filter"], first["expected"]["b04-filter"])
        self.assertEqual((self.root / "input.csv").stat().st_mtime_ns, csv_written)

    def test_incremental_generation_matches_generating_everything(self):
        whole = self.fresh_root("whole")
        parts = self.fresh_root("parts")
        expected = suite.generate(whole, SIZE_MB, list(suite.WORKLOADS))

        for name in suite.WORKLOADS:
            meta = suite.generate(parts, SIZE_MB, [name])

        self.assertEqual(meta, expected)
        for source in suite.ENCODERS:
            file = f"input.{source}"
            self.assertEqual((parts / file).read_bytes(), (whole / file).read_bytes())


if __name__ == "__main__":
    unittest.main()
