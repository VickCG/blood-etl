"""Rebuild the committed example bundles and compare them byte for byte.

Pass the release executable as argv[1].
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from delivery_data import Attempt, delivery_files, read_bundle

BINARY = Path(sys.argv[1]).resolve()
EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "store-delivery"
CASES = {
    "populated": (0, "pass", []),
    "empty": (0, "hold", ["EMPTY_INPUT", "SHARP_DECLINE"]),
    "blocked": (3, "hold",
                ["CONFLICTING_KEYS", "DUPLICATE_KEYS", "SHARP_DECLINE", "REVIEW_REQUIRED"]),
}


def opened(directory):
    attempt = object.__new__(Attempt)
    attempt.directory = directory
    attempt.job_path = directory / "job.json"
    attempt.job = json.loads(attempt.job_path.read_text())
    return attempt


def check_case(root, name):
    code, status, reasons = CASES[name]
    committed = opened(EXAMPLES / name)
    copy = root / name
    shutil.copytree(committed.directory, copy, ignore=shutil.ignore_patterns("delivery"))
    process = subprocess.run([str(BINARY), "bundle", "job.json"], cwd=copy, capture_output=True)
    assert process.returncode == code, (name, process.returncode, process.stderr)

    rebuilt = opened(copy)
    assert delivery_files(rebuilt) == delivery_files(committed), (name, "bundle differs")
    quality = read_bundle(committed)["quality"]
    assert (quality["status"], quality["reasons"]) == (status, reasons), (name, quality)


def main():
    for name in CASES:
        with tempfile.TemporaryDirectory() as directory:
            check_case(Path(directory), name)
        print("ok", name, flush=True)
    print("PASS: example bundles are reproducible")


if __name__ == "__main__":
    main()
