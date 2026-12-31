"""Version 2 processing: peak memory does not grow with the number of stores.

Pass the release executable as argv[1]. Needs GNU time at /usr/bin/time.
"""
import json
import sys
import tempfile
from pathlib import Path

from delivery_data import run_engine, store
from processing_data import applied, approve_period, build_period, empty_state, read_processing

BINARY = Path(sys.argv[1]).resolve()
SMALL_ROWS = 20_000
LARGE_ROWS = 80_000
GROWTH_LIMIT_KIB = 32 * 1024
PEAK_LIMIT_KIB = 512 * 1024


def shops(count):
    padding = "x" * 300
    return [store(f"{number:06}", name=f"Sample Tea {number} {padding}",
                  address=f"{number} Example Street, Ward One")
            for number in range(count)]


def measured(attempt):
    report = attempt.directory / "peak-rss"
    timer = ("/usr/bin/time", "-f", "%M", "-o", str(report))
    result = run_engine(BINARY, "bundle", attempt.job_path, prefix=timer)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
    assert json.loads(result.stdout)
    return read_processing(attempt), int(report.read_text().split()[-1])


def peaks_of(root, count):
    rows = shops(count)
    held, first_peak = measured(build_period(root, f"held-{count}", rows))
    assert held["quality"]["reasons"] == ["NO_BASELINE"], held["quality"]
    approval = [approve_period(held)]
    passed, approved_peak = measured(
        build_period(root, f"passed-{count}", rows, decisions=approval))
    assert len(passed["streams"]["ready"]) == count, passed["quality"]
    state = applied(empty_state(), passed)
    repeat, compared_peak = measured(build_period(root, f"next-{count}", rows, state=state))
    assert repeat["quality"]["status"] == "pass" and not repeat["streams"]["ready"]
    return dict(first=first_peak, approved=approved_peak, compared=compared_peak)


def main():
    with tempfile.TemporaryDirectory() as directory:
        small = peaks_of(Path(directory), SMALL_ROWS)
    with tempfile.TemporaryDirectory() as directory:
        large = peaks_of(Path(directory), LARGE_ROWS)
    print(json.dumps(dict(peak_rss_kib={SMALL_ROWS: small, LARGE_ROWS: large})))
    for run, peak in large.items():
        assert peak <= PEAK_LIMIT_KIB, ("peak memory is too high", run, peak)
        assert peak - small[run] <= GROWTH_LIMIT_KIB, ("memory grows with rows", run, peak)


if __name__ == "__main__":
    main()
