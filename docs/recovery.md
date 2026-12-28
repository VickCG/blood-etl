# Recovery experiment

[recovery_test.py](../tests/recovery_test.py) kills a typed JSONL run 30 times, resumes it and compares the result with an uninterrupted run and with expected rows computed independently in [recovery_data.py](../tests/recovery_data.py).

## Run

Linux with systemd user scopes, strace, GNU time, Python 3.11 or later and free disk of about 1.3 times the input size. From the repository root, with a release build:

```sh
python3 tests/recovery_test.py /path/to/blood-etl --work /path/to/scratch --report report.json
```

Use --size-mib for a shorter rehearsal. Every attempt runs with one CPU, 512 MiB of memory and swap disabled.

## Method

- A seeded source with identical repeated rows, malformed and non-object lines, null, empty and missing values, failed casts, filtered rows, CRLF endings and UTF-8 fields up to 60,000 characters.
- 16 kills injected by strace on entry to a system call: at the part rename, the reject rename, the manifest rename and the directory sync that follows it, four of each. The state on disk is asserted for each.
- 10 kills after a seeded number of new parts and 4 after a seeded delay below 0.4 s.
- After the last resume, the manifest and every part and reject file must match the uninterrupted run byte for byte. Each output row must match the expected value at its source position.

## Result, 2026-12-28

Commit d90b471 with the first-checkpoint fix described below, Blood 0.0.25 release build, Ubuntu 24.04 x86-64 under Multipass, kernel 6.8.0-155, 2 vCPUs, seed 20261228. The [raw report](../experiments/recovery/2gib-seed-20261228.json) holds every attempt.

All 30 interruptions recovered and the output matched. The first-checkpoint case also recovered.

| Measure | Value |
| --- | --- |
| Input | 2,147,483,688 bytes, 506,094 rows |
| Rows emitted, rejected, filtered | 459,033, 32,128, 14,933 |
| Parts | 337, the last kill left 298 committed |
| Uninterrupted run | 50.3 s here, 31.8 s in an earlier run of the same experiment |
| All 31 attempts together | 85.7 s |
| Process start to first new commit, attempts without strace | minimum 0.12 s, median 0.24 s, maximum 0.45 s |
| Peak process RSS, uninterrupted and final run | 6,656 KiB |
| Output directory at end | 358,356,081 bytes, including 12 leftover temporary files |

The combined attempt time includes work redone after each kill and strace overhead on 16 attempts, so it is not a clean measure of restart cost. Elapsed times vary widely on this shared VM. A restart reads every committed part again before continuing.

## Fixed: first checkpoint

The first run of this experiment, on commit d90b471, found that a run killed before its first manifest was renamed into place could not resume. The temporary file made the directory look used, so every later run exited 1. The legacy runner, configured pipelines and connector export shared the rule. All three now treat a directory holding only temporary files of their own state file as new. [first_checkpoint_test.py](../tests/first_checkpoint_test.py) failed for all three before the change and passes after it.

## Not covered

- Power loss, full disks and network filesystems. A process kill does not show that data survives a power cut.
- CSV input, including kills around quoted multi-line records.
- Interruptions of the legacy two-path runner and of connector exports after their first checkpoint.
- More than one seed, or memory including filesystem cache.
- Full-width output. The plan drops a padding column so the run fits the test disk.

Leftover temporary files from killed runs are never removed.
