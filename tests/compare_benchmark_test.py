"""Test tool selection and resume in the speed comparison without running any tool.

Runs on any system: processes, the machine description and measurements are replaced.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "benchmarks/compare_benchmark.py"
SPEC = importlib.util.spec_from_file_location("compare_benchmark", SCRIPT)
compare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(compare)

ALL_TOOLS = ["blood", "duckdb", "sling"]


class Fixture:
    def __init__(self, root):
        self.work = root / "work"
        self.report = root / "report.json"
        self.binaries = {name: self.executable(root / name, name) for name in ALL_TOOLS}
        self.versions = dict(duckdb="v1.4.3", sling="Version: 1.6.10")
        self.commands = []
        self.measured = []

    def executable(self, path, content):
        path.write_text(content)
        path.chmod(0o755)
        return path

    def arguments(self, supplied=ALL_TOOLS, selected=(), extra=()):
        argv = ["compare_benchmark.py", "--work", str(self.work), "--report", str(self.report),
                "--size-mib", "0", "--runs", "2", *extra]
        for name in supplied:
            argv += [f"--{name}", str(self.binaries[name])]
        for name in selected:
            argv += ["--tool", name]
        return argv

    def fake_process(self, command, **options):
        self.commands.append([str(part) for part in command])
        output = "100000 100000\n"
        for name in ("duckdb", "sling"):
            if str(command[0]) == str(self.binaries[name].resolve()):
                output = self.versions[name]
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    def fake_measure(self, tools, tool, workload, source):
        self.measured.append((workload, tool))
        part = self.work / "part-0.jsonl"
        part.write_text("{}\n")
        return dict(exit=0, seconds=1.0, sync_seconds=0.0, rss_kib=1), [part]

    def main(self, **arguments):
        output = io.StringIO()
        with mock.patch.object(sys, "argv", self.arguments(**arguments)), \
                mock.patch.object(compare.subprocess, "run", self.fake_process), \
                mock.patch.object(compare, "measure", self.fake_measure), \
                mock.patch.object(compare, "read_memory", return_value="MemTotal: 1 kB"), \
                mock.patch.object(compare, "check_rows", return_value="match"), \
                contextlib.redirect_stdout(output):
            compare.main()
        return json.loads(self.report.read_text())

    def refusal(self, **arguments):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            try:
                self.main(**arguments)
            except SystemExit as stop:
                return f"{stop.code} {errors.getvalue()}"
        raise AssertionError("the invocation was accepted")

    def started(self):
        return {Path(command[0]).name for command in self.commands}


class SelectionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.fixture = Fixture(Path(directory.name).resolve())

    def test_two_selected_tools_need_no_sling(self):
        report = self.fixture.main(supplied=["blood", "duckdb"], selected=["blood", "duckdb"])
        self.assertNotIn("sling", self.fixture.started())
        self.assertNotIn("sling", report["environment"])
        self.assertNotIn("sling_settings", report["environment"])
        self.assertFalse((self.fixture.work / "headed.csv").exists())
        self.assertEqual({run["tool"] for run in report["runs"]}, {"blood", "duckdb"})

    def test_blood_alone_starts_no_other_tool(self):
        report = self.fixture.main(supplied=["blood"], selected=["blood"])
        self.assertTrue(self.fixture.started() <= {"systemd-run"})
        self.assertNotIn("duckdb", report["environment"])
        self.assertIn("blood_etl_sha256", report["environment"])

    def test_no_selector_rotates_all_three_tools(self):
        self.fixture.main()
        jsonl = [tool for workload, tool in self.fixture.measured if workload == "jsonl"]
        self.assertEqual(jsonl, ["blood", "duckdb", "sling", "duckdb", "sling", "blood"])
        self.assertTrue((self.fixture.work / "headed.csv").exists())

    def test_missing_selected_tool_stops_before_input_generation(self):
        message = self.fixture.refusal(supplied=["blood", "duckdb"])
        self.assertIn("--sling", message)
        self.assertFalse((self.fixture.work / "input.csv").exists())
        self.assertEqual(self.fixture.commands, [])

    def test_unusable_selected_path_stops_before_input_generation(self):
        self.fixture.binaries["duckdb"].chmod(0o644)
        message = self.fixture.refusal(selected=["duckdb"])
        self.assertIn("--duckdb", message)
        self.assertFalse((self.fixture.work / "input.csv").exists())

    def test_repeated_selector_runs_a_tool_once_per_round(self):
        report = self.fixture.main(selected=["blood", "blood"])
        self.assertEqual(len(report["runs"]), 4)


class ResumeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.fixture = Fixture(Path(directory.name).resolve())

    def resume(self, **arguments):
        return self.fixture.main(extra=["--resume"], **arguments)

    def assert_refused(self, expected, **arguments):
        before = self.fixture.report.read_bytes()
        measured = len(self.fixture.measured)
        message = self.fixture.refusal(extra=["--resume", *arguments.pop("extra", [])], **arguments)
        self.assertIn(expected, message)
        self.assertEqual(self.fixture.report.read_bytes(), before)
        self.assertEqual(len(self.fixture.measured), measured)

    def rewrite(self, change):
        report = json.loads(self.fixture.report.read_text())
        change(report)
        self.fixture.report.write_text(json.dumps(report))

    def test_finished_triples_are_skipped_and_missing_ones_run_once(self):
        self.fixture.main()
        self.rewrite(lambda report: report["runs"].pop(3))
        self.fixture.measured.clear()
        report = self.resume()
        self.assertEqual(len(self.fixture.measured), 1)
        triples = [(run["workload"], run["tool"], run["run"]) for run in report["runs"]]
        self.assertEqual(len(set(triples)), 12)
        self.assertEqual(len(triples), 12)

    def test_old_three_tool_report_stays_readable(self):
        self.fixture.main()
        old_keys = ["kernel", "cpus", "memory", "memory_max", "cpu_quota", "cpu_max_in_scope",
                    "duckdb", "sling", "blood_etl_sha256", "seed", "duckdb_settings",
                    "sling_settings", "order", "page_cache"]
        self.rewrite(lambda report: report.update(
            environment={key: report["environment"][key] for key in old_keys}))
        self.fixture.measured.clear()
        report = self.resume()
        self.assertEqual(self.fixture.measured, [])
        self.assertEqual(len(report["runs"]), 12)

    def test_summary_leaves_out_tools_that_are_not_selected(self):
        self.fixture.main()
        report = self.resume(supplied=["blood", "duckdb"], selected=["blood", "duckdb"])
        self.assertEqual(len(report["runs"]), 12)
        self.assertEqual({row["tool"] for row in report["summary"]}, {"blood", "duckdb"})

    def test_changed_binary_is_refused(self):
        self.fixture.main()
        self.fixture.binaries["blood"].write_text("another build")
        self.assert_refused("blood_etl_sha256")

    def test_changed_version_is_refused(self):
        self.fixture.main()
        self.fixture.versions["duckdb"] = "v1.5.0"
        self.assert_refused("duckdb")

    def test_changed_input_is_refused(self):
        self.fixture.main()
        self.assert_refused("input", extra=["--size-mib", "1"])

    def test_changed_seed_is_refused(self):
        self.fixture.main()
        self.rewrite(lambda report: report["environment"].update(seed=1))
        self.assert_refused("seed")

    def test_changed_limit_is_refused(self):
        self.fixture.main()
        self.rewrite(lambda report: report["environment"].update(memory_max="1G"))
        self.assert_refused("memory_max")

    def test_report_without_a_selected_tool_is_refused(self):
        self.fixture.main(selected=["blood"])
        self.assert_refused("duckdb", selected=["blood", "duckdb"])

    def test_report_without_an_environment_is_refused(self):
        self.fixture.main()
        self.fixture.report.write_text("{}")
        self.assert_refused("report")

    def test_refusal_does_not_depend_on_assertions(self):
        self.assertNotIn("assert ", SCRIPT.read_text())


if __name__ == "__main__":
    unittest.main()
