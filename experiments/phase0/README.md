# Phase 0 feasibility probe

Run `sh experiments/phase0/run.sh` from the repository root on Linux x86-64 with Blood 0.0.25 on PATH, Python 3, GNU time and a working Blood build toolchain. Use a disposable scratch environment. Keep Python assertions enabled. The wrapper checks the compiler version, runs Blood tests, builds a temporary executable and runs the experiment.

## Measured results

Ubuntu 24.04 LTS on Multipass, x86-64, Blood 0.0.25 (store vintage e480e909), release build. The executable was 305,496 bytes and required the Linux dynamic loader and glibc. It has no external Blood packages. This is a dynamically linked binary.

| Input | Peak child RSS | Elapsed |
| --- | ---: | ---: |
| 10 MiB | 1,920 KiB | 0.042 s |
| 100 MiB | 1,920 KiB | 0.328 s |

One observation per size. The timed process decodes and re-encodes repeated 128-byte JSONL records from a temporary file to /dev/null. GNU time measures the child. Elapsed time includes process startup. No memory cap or CPU quota was applied. These results cover neither full-pipeline memory nor output durability costs.

The Blood program processes one record at a time with a 1 MiB line limit and a fixed schema (unsigned 64-bit id and string name). It stops on failure. It is a schema projection, not a general JSON round-trip utility. Discard partial output on nonzero exit. Both Blood tests passed, covering Unicode with a large integer and invalid input. The Python harness also checked empty input, duplicates, batch boundaries, malformed and oversized records.

## Recovery boundary

Python owns the checkpoint protocol in this experiment. Each 1 MiB batch runs in a new Blood process. The harness syncs and publishes part 3 of 5, then kills the coordinator before advancing the cursor. A fresh coordinator resumes from cursor 2, replaces the orphan and checks all five parts byte for byte. This passed for the synthetic input. The production runner still needs native checkpointing, locking, source identity, compatibility checks and additional crash points. This test does not simulate power loss.

## Connector assessment

The installed compiler's share/skill/pkg.sig lists yaml.parse and pg.connect. The Parquet signatures inspected cover metadata and queries. No writer entry point was identified there. The VM lacked an offline Git mirror for all three packages, and the remote Git probe timed out. No external connector was compiled or exercised. Do not infer production support from signatures.

Next, verify a pinned package checkout on a connected Linux host. Test YAML validation with duplicate and unknown keys, a read-only PostgreSQL snapshot against a disposable database, and a Parquet writer against an independent reader. Keep JSONL as the first output target until writer compatibility is demonstrated.
