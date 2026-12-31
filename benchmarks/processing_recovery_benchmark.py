"""Time and peak memory of a matching period with candidate recovery off and on. Needs GNU time.

Arguments: the release executable and the number of synthetic stores.
"""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from delivery_data import store  # noqa: E402
from processing_data import (MATCHING, applied, approve_period, build_period,  # noqa: E402
                             empty_state, policy_text, process, read_processing)

DEFAULT_POLICY = policy_text(matching=True)
POLICIES = {
    "default": DEFAULT_POLICY,
    "recovery": DEFAULT_POLICY.replace(MATCHING, MATCHING + "  recovery: candidate-recovery-1\n"),
}
CHURN_DIVISOR = 10
STORES_PER_MARKET = 8
WARDS = 20
STREETS = 200


def prior_address(index):
    if index % 2 == 0:
        return f"Gian {index % 9 + 1} chợ Market{index // STORES_PER_MARKET}, Ward {index % WARDS}"
    return f"{index} Road{index % STREETS}, Ward {index % WARDS}"


def moved_address(index):
    if index % 2 == 0:
        return f"chợ Market{index // STORES_PER_MARKET}, Ward {index % WARDS + WARDS}"
    return prior_address(index)


def prior_rows(count):
    return [store(f"A{index}", name=f"Tea {index}", address=prior_address(index))
            for index in range(count)]


def current_rows(count):
    churned = count // CHURN_DIVISOR
    moved = [store(f"B{index}", name=f"Tea {index} Shop", address=moved_address(index))
             for index in range(churned)]
    return moved + prior_rows(count)[churned:]


def approved_state(binary, root, rows):
    held = process(binary, build_period(root, "base-held", rows, matching=True))
    approval = [approve_period(held)]
    passed = process(binary, build_period(root, "base", rows, matching=True, decisions=approval))
    return applied(empty_state(), passed)


def measure(binary, attempt):
    """GNU time starts the engine, so its memory does not include the rows this script holds."""
    measured = attempt.directory / "time.txt"
    subprocess.run(["/usr/bin/time", "-f", "%e %M", "-o", str(measured), str(binary), "bundle",
                    str(attempt.job_path)], env={}, stdout=subprocess.DEVNULL, check=True)
    seconds, peak_rss_kib = measured.read_text().split()
    return dict(seconds=float(seconds), peak_rss_kib=int(peak_rss_kib))


def report(binary, root, state, name, rows):
    attempt = build_period(root, name, rows, state=state, policy=POLICIES[name])
    measured = measure(binary, attempt)
    bundle = read_processing(attempt)
    reasons = [entry["reasons"] for entry in bundle["streams"]["review"]
               if entry["kind"] == "match"]
    measured.update(variant=name, match_cases=len(reasons),
                    recovered=sum("RECOVERED_CANDIDATE" in entry for entry in reasons),
                    oversized_blocks=bundle["quality"]["matching"]["oversized_blocks"])
    return measured


def main():
    binary, count = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        state = approved_state(binary, root, prior_rows(count))
        rows = current_rows(count)
        print(json.dumps(dict(stores=count, churned=count // CHURN_DIVISOR,
                              cpus=os.cpu_count(), machine=platform.platform())))
        for name in POLICIES:
            print(json.dumps(report(binary, root, state, name, rows)), flush=True)


if __name__ == "__main__":
    main()
