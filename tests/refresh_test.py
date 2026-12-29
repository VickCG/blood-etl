"""Refresh a list of immutable partitions: reuse, refusals, crashes and a clean rebuild.

Linux with strace. Pass the release executable as argv[1]. Pass a previous release as argv[2] to
check that it refuses a collection plan without writing anything.
"""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BINARY = Path(sys.argv[1]).resolve()
PREVIOUS = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
SECRET = "row-secret-4711"
ROWS = 40
FAULTS = (("fsync", "signal=KILL"), ("fsync", "error=EIO"), ("renameat", "signal=KILL"),
          ("renameat", "error=EIO"), ("write", "error=ENOSPC"), ("openat", "error=ENOSPC"))
MOST_CALLS = 200
SPARSE_AFTER = 40


class Collection:
    def __init__(self, root, directory="state"):
        root.mkdir(exist_ok=True)
        self.root = root
        self.state = root / directory
        self.state.mkdir()
        self.directory = directory
        self.names = []
        self.upper = "keep"
        self.output = "jsonl"

    def add(self, name, rows=ROWS, start=None):
        first = len(self.names) * 1000 if start is None else start
        lines = [f"{first + n},{SECRET if n % 17 else ''},{n % 3}\n" for n in range(1, rows + 1)]
        (self.root / name).write_text("id,name,keep\n" + "".join(lines))
        self.names.append(name)

    def write_plan(self):
        columns = [dict(field=f, alias=f, trim=True, required=True) for f in ("id", "name", "keep")]
        kinds = (("integer", "keep", None), ("string", self.upper, None), ("integer", "keep", None))
        rules = [dict(kind=k, casing=c, fallback=None, equals=None) for k, c, _ in kinds]
        rules[2]["equals"] = "1"
        plan = dict(version=2, input="", directory=self.directory, format="csv",
                    output=self.output, columns=columns)
        document = dict(partitions=self.names, plan=plan, header=True, rules=rules)
        (self.root / f"{self.directory}.json").write_text(json.dumps(document))

    def command(self, action="refresh", binary=BINARY):
        return [str(binary), action, f"{self.directory}.json"]

    def run(self, code=(0, 3), prefix=(), action="refresh", binary=BINARY):
        self.write_plan()
        done = subprocess.run([*prefix, *self.command(action, binary)], cwd=self.root,
                              capture_output=True, text=True, timeout=300)
        assert done.returncode in code, (action, done.returncode, done.stdout, done.stderr)
        assert SECRET not in done.stderr, done.stderr
        return done

    def refresh(self):
        return json.loads(self.run().stdout)

    def index(self):
        return json.loads((self.state / "generation.json").read_text())

    def published(self):
        outputs = []
        for partition in self.index()["partitions"]:
            directory = self.state / partition["directory"]
            for number in range(partition["parts"]):
                outputs.append((directory / f"part-{number}.{self.output}").read_bytes())
                outputs.append((directory / f"reject-{number}.jsonl").read_bytes())
        return b"".join(outputs)

    def snapshot(self):
        return {path.relative_to(self.state).as_posix(): path.read_bytes()
                for path in sorted(self.state.rglob("*")) if path.is_file()}

    def rebuild(self):
        other = Collection(self.root, "rebuild")
        other.names = list(self.names)
        other.upper = self.upper
        report = other.refresh()
        outputs = other.published()
        shutil.rmtree(other.state)
        return report, outputs

    def refused(self, error):
        before = self.snapshot()
        done = self.run(code=(1,))
        assert done.stderr.startswith(error) and "hint: " in done.stderr, done.stderr
        assert done.stdout == "" and self.snapshot() == before, (error, "refusal changed state")


def check_append_and_reuse(root):
    collection = Collection(root)
    collection.add("january.csv")
    first = collection.refresh()
    assert (first["generation"], first["reused"], first["added"]) == (1, 0, 1), first
    assert first["rejected"] > 0 and first["filtered"] > 0, first
    january = collection.published()
    collection.add("february.csv")
    second = collection.refresh()
    assert (second["generation"], second["reused"], second["added"]) == (2, 1, 1), second
    assert second["transformed_bytes"] == (root / "february.csv").stat().st_size, second
    assert second["verified_input_bytes"] == sum((root / n).stat().st_size for n in collection.names)
    assert second["verified_output_bytes"] == first["written_bytes"], (first, second)
    assert collection.published().startswith(january)
    before = collection.snapshot()
    stamps = {p: p.stat().st_mtime_ns for p in collection.state.rglob("*") if p.is_file()}
    again = collection.refresh()
    assert (again["generation"], again["added"], again["written_bytes"]) == (2, 0, 0), again
    assert collection.snapshot() == before
    assert {p: p.stat().st_mtime_ns for p in stamps} == stamps
    report, outputs = collection.rebuild()
    assert outputs == collection.published()
    assert [report[k] for k in ("rows", "rejected", "filtered")] == [
        second[k] for k in ("rows", "rejected", "filtered")]


def two_months(root):
    collection = Collection(root)
    collection.add("january.csv")
    collection.add("february.csv")
    collection.refresh()
    return collection


def check_changed_history(root):
    collection = two_months(root)
    path = root / "january.csv"
    original = path.read_bytes()
    stamp = path.stat()
    path.write_bytes(original.replace(b"\n3,", b"\n9,"))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert path.stat().st_size == stamp.st_size and path.stat().st_mtime_ns == stamp.st_mtime_ns
    collection.refused("E_PARTITION_CHANGED: partition 1")
    path.unlink()
    path.write_bytes(original)
    assert collection.refresh()["added"] == 0, "identical content in a new file is reused"


def check_refused_lists(root):
    collection = two_months(root)
    collection.add("march.csv")
    names = list(collection.names)
    january, february, march = names
    cases = [([january], "E_PARTITION_REMOVED: partition 2"),
             ([february, january], "E_PARTITION_ORDER: partition 1"),
             ([january, march], "E_PARTITION_ORDER: partition 2"),
             ([march, january, february], "E_PARTITION_ORDER: partition 1"),
             ([january, february, january], "E_PARTITION_DUPLICATE: partition 3")]
    for listed, error in cases:
        collection.names = listed
        collection.refused(error)
    shutil.copy(root / january, root / "copy.csv")
    collection.names = [january, february, "copy.csv"]
    collection.refused("E_PARTITION_DUPLICATE: partition 3")
    collection.names = [january, february, "missing.csv"]
    collection.refused("E_PIPELINE")
    collection.names = names
    collection.upper = "upper"
    collection.refused("E_PLAN_CHANGED")
    collection.upper = "keep"
    assert collection.refresh()["added"] == 1


def check_damaged_state(root):
    collection = two_months(root)
    collection.add("march.csv")
    path = collection.state / "generation.json"
    original = path.read_bytes()
    newer = original.replace(b'"version":1', b'"version":2', 1)
    edited = original.replace(b'"generation":1', b'"generation":7', 1)
    for damaged in (b"", b"{", newer, edited):
        assert damaged != original
        path.write_bytes(damaged)
        collection.refused("E_PIPELINE")
    path.write_bytes(original)
    directory = collection.state / collection.index()["partitions"][0]["directory"]
    saved = (directory / "part-0.jsonl").read_bytes()
    (directory / "part-0.jsonl").write_bytes(saved[:-1])
    collection.refused("E_PIPELINE")
    (directory / "part-0.jsonl").unlink()
    collection.refused("E_PIPELINE")
    (directory / "part-0.jsonl").write_bytes(saved)
    holder = os.open(collection.state, os.O_RDONLY)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)
        collection.refused("E_PIPELINE")
    finally:
        os.close(holder)
    path.unlink()
    collection.refused("E_PIPELINE")


def check_other_commands(root):
    collection = Collection(root)
    collection.add("january.csv")
    assert collection.run(action="validate", code=(0,)).stdout == '{"valid":true}\n'
    collection.run(action="run", code=(2,))
    collection.run(action="preview", code=(2,))
    assert list(collection.state.iterdir()) == []
    (collection.state / "notes.txt").write_text("unrelated")
    collection.refused("E_PIPELINE")
    if PREVIOUS:
        (collection.state / "notes.txt").unlink()
        for action in ("validate", "run"):
            collection.run(action=action, code=(2,), binary=PREVIOUS)
        assert list(collection.state.iterdir()) == []


def injected(syscall, fault, occurrence, trace):
    return ["strace", "-f", "-qq", "-o", trace, "-e", f"trace={syscall}",
            "-e", f"inject={syscall}:{fault}:when={occurrence}"]


def interrupt(collection, point):
    with tempfile.NamedTemporaryFile() as trace:
        done = collection.run(code=(0, 1, 2, 3, -9, 137), prefix=injected(*point, trace.name))
        is_injected = b"(INJECTED)" in Path(trace.name).read_bytes()
        return done.returncode, is_injected or done.returncode in (-9, 137)


def check_every_boundary(root):
    collection = Collection(root)
    collection.add("january.csv")
    collection.refresh()
    first = collection.published()
    saved = root / "saved"
    shutil.copytree(collection.state, saved)
    collection.add("february.csv")
    collection.add("march.csv")
    collection.refresh()
    expected = collection.published()
    counts = {}
    for syscall, fault in FAULTS:
        occurrence = 1
        while occurrence < MOST_CALLS:
            shutil.rmtree(collection.state)
            shutil.copytree(saved, collection.state)
            code, was_injected = interrupt(collection, (syscall, fault, occurrence))
            if not was_injected:
                break
            index = collection.index()
            assert collection.published() == {1: first, 2: expected}[index["generation"]], (
                syscall, fault, occurrence, "published generation is not readable")
            assert code != 0 and code != 3 or index["generation"] == 2, (syscall, occurrence)
            resumed = collection.refresh()
            assert resumed["generation"] == 2 and collection.published() == expected, (
                syscall, fault, occurrence)
            occurrence += 1 if occurrence < SPARSE_AFTER else 7
        counts[f"{syscall} {fault}"] = occurrence - 1
    assert all(counts.values()), counts
    print("interrupted append", counts, flush=True)


def check_first_refresh_interrupted(root):
    collection = Collection(root)
    collection.add("january.csv")
    collection.add("february.csv")
    for occurrence in (1, 2, 4, 8, 12):
        shutil.rmtree(collection.state)
        collection.state.mkdir()
        code, was_injected = interrupt(collection, ("renameat", "signal=KILL", occurrence))
        if not was_injected:
            assert occurrence > 4, "the first refresh was never interrupted"
            break
        index = collection.state / "generation.json"
        assert code in (-9, 137), (occurrence, code)
        assert not index.exists() or collection.index()["partitions"] == [], occurrence
        report = collection.refresh()
        assert (report["generation"], report["added"]) == (1, 2), report


def check_hundred_partitions(root):
    collection = Collection(root)
    for number in range(100):
        collection.add(f"p{number:03}.csv")
    first = collection.refresh()
    assert first["added"] == 100 and first["rows"] == 100 * ROWS, first
    collection.add("p100.csv")
    second = collection.refresh()
    assert (second["reused"], second["added"]) == (100, 1), second
    assert second["transformed_bytes"] * 50 < second["verified_input_bytes"], second
    assert collection.refresh()["added"] == 0
    report, outputs = collection.rebuild()
    assert outputs == collection.published() and report["rows"] == second["rows"]
    with (root / "p050.csv").open("a") as stream:
        stream.write("999999,late,1\n")
    collection.refused("E_PARTITION_CHANGED: partition 51")


def main():
    checks = [check_append_and_reuse, check_changed_history, check_refused_lists,
              check_damaged_state, check_other_commands, check_first_refresh_interrupted,
              check_every_boundary, check_hundred_partitions]
    with tempfile.TemporaryDirectory() as directory:
        for check in checks:
            check(Path(directory) / check.__name__)
            print("ok", check.__name__, flush=True)
    print("PASS: partitions are reused, history is protected and crashes keep a readable index")


if __name__ == "__main__":
    main()
