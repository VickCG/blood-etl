# Legacy fixed-schema JSONL runner

For configurable CSV and JSONL jobs, see [configured pipelines](pipelines.md). The instructions below use version 1 manifests.

Linux x86-64, Blood 0.0.30. The csv, yaml and bsqlite packages are pinned in package.lock, and `blood pkg fetch` downloads them once on a new machine, which needs network access. From the repository root, build and run the tests with a disposable executable outside the source tree.

```sh
work=$(mktemp -d)
blood pkg fetch
blood test
blood build --release -o "$work/blood-etl"
python3 tests/legacy_test.py "$work/blood-etl"
mkdir "$work/out"
printf '%s\n' '{"id":1,"name":"  Hà Nội  "}' > "$work/input.jsonl"
"$work/blood-etl" run "$work/input.jsonl" "$work/out"
cat "$work/out/part-0.jsonl"
```

Python is used only by the integration checks. The executable handles reading, transformation, locking, durable writes and restart. Supply a regular immutable UTF-8 JSONL file and an existing empty private directory on a trusted local filesystem. Keep the input outside the destination. Run the same command to resume. A run killed while writing its first manifest leaves only a temporary manifest file, which the next run ignores. [first_checkpoint_test.py](../tests/first_checkpoint_test.py) covers this for every command with state, using strace.

The fixed projection emits an unsigned 64-bit id and a trimmed string name. Other fields are not preserved. Decode failures and blank names produce one-based source line numbers in reject-N.jsonl. Reader failures such as oversized lines (1 MiB limit) stop the run. A batch closes after reaching 1 MiB of encoded output including rejects, so it may exceed the target by one record.

Exit 0 indicates success, 1 indicates a run error, 2 indicates bad arguments and 3 indicates completion with rejected lines. The final JSON on stdout mirrors manifest.json. Rows include rejects. Read only complete exports, in numeric order from part-0.jsonl through part-(parts minus one). Ignore unreferenced files. Never combine results by globbing the directory.

## Recovery and limits

Each batch publishes both files before updating the manifest. An interrupted batch can be rewritten. Restart replays the input and verifies the bytes of every committed part before continuing. This saves writes but still costs a full scan. Input identity uses device, inode, length and change time. This assumes an immutable source and trusted manifest, not adversarial tampering. Never edit or share the working directory with other tools.

The Linux integration test kills the native process after a checkpoint during a 32 MiB export, resumes, compares all 262,144 output rows and verifies the first committed part was not rewritten. It also checks changed input, lock contention, corrupted output, empty input, usage errors and rejected rows. Power loss, full disks, malicious manifests and network filesystems are outside this test. YAML plans belong to [typed pipelines](typed-pipelines.md), and database commands to [connectors](connectors.md).
