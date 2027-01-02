# Configured CSV and JSONL pipelines

Use Linux x86-64 with Blood 0.0.30. From the repository root:

```sh
work=$(mktemp -d)
blood pkg fetch
blood test
blood build --release -o "$work/blood-etl"
python3 tests/legacy_test.py "$work/blood-etl"
python3 tests/pipeline_test.py "$work/blood-etl"
mkdir "$work/out"
cd "$work"
printf '%s\n' '" Hà Nội ",001' > input.csv
cat > plan.json <<'JSON'
{
  "version": 1,
  "input": "input.csv",
  "directory": "out",
  "format": "csv",
  "output": "jsonl",
  "columns": [
    {"field": "city", "alias": "label", "trim": true, "required": true},
    {"field": "code", "alias": "key", "trim": false, "required": false}
  ]
}
JSON
./blood-etl validate plan.json
./blood-etl run plan.json
./blood-etl inspect out
cat out/part-0.jsonl
```

Expected row: `{"label":"Hà Nội","key":"001"}`. No Python runtime is required by the executable.

## Contract

- Paths resolve against the working directory. Use a finite immutable regular input, a private local output directory and a trusted manifest. Start with an empty directory. Keep all other files outside it. Temporary manifest files left by a killed first run do not count.
- The UTF-8 JSON plan is limited to 16 KiB. All six top-level fields and all four keys per column are mandatory. Use 1–64 distinct nonempty field names and distinct nonempty aliases. Validation checks the plan only. Inspect reads the v2 manifest without checking the parts.
- Both formats accept csv or jsonl. CSV is positional, headerless and comma-separated with double-quoted fields, doubled quotes, LF or CRLF and embedded newlines. Each record must have exactly the configured number of fields. The official Blood csv package splits fields. The ETL reader still owns record boundaries and byte offsets, so a carriage return inside an unquoted field stays part of the value. CSV output quotes every field. JSONL selects string fields by name, drops unselected fields and writes aliases as keys. Missing, null and non-string selections are rejected. Required checks for a nonempty string after optional trimming. No implicit numeric conversion.
- Each logical record is limited to 1 MiB. Invalid UTF-8, oversized rows and unclosed quoted fields stop execution. Recoverable bad records produce one-based logical record numbers in reject-N.jsonl. Exit codes are 0 for success, 1 for run errors, 2 for invalid plans or usage and 3 for completion with rejects.
- Read only complete exports in numeric order from part-0 through parts minus one using the configured extension. Ignore unreferenced files. Rows include rejects. An empty input produces no parts.

## Compressed output

Set `output` to `jsonl.zst` or `csv.zst` to write each part as one zstd frame, named `part-N.jsonl.zst` or `part-N.csv.zst`. Read them with `zstd -dc`, or concatenate them in numeric order first: the frames decompress to the same bytes as the plain parts. Parts close at the same rows as plain output. Reject files stay plain. The checkpoint checksum covers the compressed bytes, so do not recompress a part while a job can still resume. Compression costs CPU time and memory. Plans written for database targets always stage plain JSONL.

## Checkpoint contract

The configured runner has a separate version 2 manifest. Keep existing version 1 exports on the [legacy CLI](legacy-runner.md). Use a new directory when changing modes or plans. Neither mode migrates state in place.

The new runner locks the output directory and reads 256 KiB chunks by absolute byte position. It writes each part to temporary files 256 KiB at a time, and publishes output and rejects together after about 16 MiB of output or 128 MiB of input, before recording the next logical record boundary. Any bytes read ahead remain outside the cursor. A finished part is synced to disk on a second thread while the next one is filled, and is published after the next one is ready. That early sync only saves time: publishing syncs again on the descriptor that wrote the part, so Linux still reports a failed write there and the checkpoint does not advance. An interrupted run repeats the unpublished parts, at most two. A killed run can leave temporary files of up to two parts, which are never removed. Restart checks plan identity, file metadata, state integrity and the rolling checksum of prior output before reading source bytes from the saved offset. Verification still costs a scan of committed output. Checksums detect accidental changes only. Do not modify source files or checkpoints during execution.

The Linux integration test includes SIGKILL during multiline CSV, an edited cursor, same-size output corruption and changed settings. Power loss, network filesystems and partial disk failures remain unqualified.

## Reproduce the 2 GiB smoke benchmark

From the repository root, run `python3 benchmarks/projection_benchmark.py /path/to/blood-etl` with GNU time, systemd user scopes and 3 GiB free. One Ubuntu virtual machine run with CPUQuota=100%, MemoryMax=512M and MemorySwapMax=0 took 14.90 seconds and reported 3,328 KiB peak process RSS. The 524,288 identical 4 KiB JSONL rows contain padding that is dropped. The projection writes only 8.5 MiB across nine parts. All output rows were checked after timing. This is one warm-cache-prone projection run, not a full-width copy benchmark. RSS excludes filesystem cache. The script requests cgroup limits but does not measure cgroup peak. [The comparison with DuckDB and Sling](benchmarks.md) writes almost the whole input.
