"""Commands exercised under disk exhaustion and what each one must preserve."""
import json
from pathlib import Path
import random
import shutil
import sqlite3
import tempfile

ROWS = 3000
MULTI_PART_ROWS = 40_000


def row_text(number, label):
    return json.dumps(dict(id=number, name=label * 1000)) + "\n"


def mixed_input():
    return "".join("bad\n" if number % 700 == 0 else row_text(number, "a")
                   for number in range(1, ROWS + 1))


class Case:
    success_exit = 0
    free_kib = None

    def __init__(self, inputs, volume):
        self.inputs = inputs
        self.out = volume / self.name
        self.prepare()

    def reset(self):
        shutil.rmtree(self.out, ignore_errors=True)
        self.out.mkdir()

    def published(self):
        return {path.name: path.read_bytes() for path in sorted(self.out.iterdir())
                if not path.name.startswith(".")}

    def leftovers(self):
        return [path for path in self.out.iterdir() if path.name.startswith(".")]

    def resume(self, run, expected):
        code = run(self.arguments())
        assert code == self.success_exit, ("resume exit", code)
        assert self.published() == expected, "resumed output differs"


class DirectoryCase(Case):
    state_name = "manifest.json"
    extension = "jsonl"

    def check_after_failure(self, expected):
        current = self.published()
        if self.state_name not in current:
            return
        state = json.loads(current[self.state_name])
        for index in range(state["parts"]):
            names = (f"part-{index}.{self.extension}", f"reject-{index}.jsonl")
            assert [current.get(name) for name in names] == [expected.get(name) for name in names], (
                "committed part differs", index)
        assert not state.get("complete") or current == expected, "marked complete too early"


class LegacyCase(DirectoryCase):
    name = "legacy"

    def prepare(self):
        (self.inputs / "legacy.jsonl").write_text(mixed_input())

    def arguments(self):
        return ["run", str(self.inputs / "legacy.jsonl"), str(self.out)]


class PipelineCase(DirectoryCase):
    name = "pipeline"

    def prepare(self):
        source = self.inputs / "pipeline.jsonl"
        source.write_text(mixed_input())
        columns = [dict(field="name", alias="name", trim=True, required=True)]
        plan = dict(version=1, input=str(source), directory=str(self.out), format="jsonl",
                    output="jsonl", columns=columns)
        (self.inputs / "plan.json").write_text(json.dumps(plan))

    def arguments(self):
        return ["run", str(self.inputs / "plan.json")]


def noisy_row(number):
    if number % 700 == 0:
        return "bad\n"
    name = random.Random(number).randbytes(500).hex()
    return json.dumps(dict(id=number, name=name)) + "\n"


class MultiPartCase(DirectoryCase):
    """Three parts, so one is synced while the next is filled."""

    name = "multi-part"
    free_kib = [0, 64, 1024, 8192, 17408, 24576, 34816, 40960, 49152, 57344]

    def prepare(self):
        source = self.inputs / "multi.jsonl"
        if not source.exists():
            source.write_text("".join(map(noisy_row, range(1, MULTI_PART_ROWS + 1))))
        columns = [dict(field="name", alias="name", trim=True, required=True)]
        plan = dict(version=1, input=str(source), directory=str(self.out), format="jsonl",
                    output=self.extension, columns=columns)
        (self.inputs / f"{self.name}.json").write_text(json.dumps(plan))

    def arguments(self):
        return ["run", str(self.inputs / f"{self.name}.json")]


class PackedMultiPartCase(MultiPartCase):
    name = "multi-part-zstd"
    extension = "jsonl.zst"
    free_kib = [0, 64, 1024, 4096, 9216, 13312, 18432, 22528, 32768, 49152]


class SqliteExportCase(DirectoryCase):
    name = "sqlite-export"
    state_name = "watermark.json"

    def prepare(self):
        database = self.inputs / "source.db"
        database.unlink(missing_ok=True)
        with sqlite3.connect(database) as connection:
            connection.execute("CREATE TABLE etl_rows(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            connection.executemany("INSERT INTO etl_rows VALUES(?, ?)",
                                   [(n, row_text(n, "a").strip()) for n in range(1, ROWS + 1)])
        connection.close()

    def arguments(self):
        return ["sqlite-export", str(self.inputs / "source.db"), str(self.out)]


class PostgresExportCase(DirectoryCase):
    name = "pg-export"
    state_name = "watermark.json"

    def prepare(self):
        pass

    def arguments(self):
        return ["pg-export", "disk_source", str(self.out)]


class SqliteLoadCase(Case):
    name = "sqlite-load"
    column = "payload"

    def prepare(self):
        rows = "".join(row_text(number, "b") for number in range(50, ROWS + 1))
        (self.inputs / "load.jsonl").write_text(rows)

    def reset(self):
        super().reset()
        with sqlite3.connect(self.out / "target.db") as connection:
            connection.execute(
                f"CREATE TABLE etl_rows(id INTEGER PRIMARY KEY, {self.column} TEXT NOT NULL)")
            connection.executemany("INSERT INTO etl_rows VALUES(?, ?)",
                                   [(n, row_text(n, "a").strip()) for n in range(1, 101)])
        connection.close()
        self.before = self.published()

    def published(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "copy"
            shutil.copytree(self.out, copy)
            connection = sqlite3.connect(copy / "target.db")
            assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            rows = connection.execute(f"SELECT id, {self.column} FROM etl_rows ORDER BY id").fetchall()
            connection.close()
        return rows

    def arguments(self):
        return ["sqlite-load", str(self.inputs / "load.jsonl"), str(self.out / "target.db")]

    def check_after_failure(self, expected):
        assert self.published() in (self.before, expected), "database is partly loaded"


class SqliteColumnLoadCase(SqliteLoadCase):
    name = "sqlite-load-columns"
    column = "name"

    def arguments(self):
        return ["sqlite-load-columns", str(self.inputs / "load.jsonl"),
                str(self.out / "target.db"), "etl_rows"]


class SqliteJobCase(SqliteLoadCase):
    name = "sqlite-job"
    column = "name"

    def prepare(self):
        source = self.inputs / "job.jsonl"
        source.write_text("".join(row_text(number, "b") for number in range(1, ROWS + 1)))
        job = dict(version=3, source=dict(format="jsonl", path=str(source)),
                   target=dict(type="sqlite", path=str(self.out / "target.db"), table="etl_rows"),
                   state=str(self.out / "state"),
                   columns=dict(id=dict(type="integer"), name=dict()))
        (self.inputs / "job.json").write_text(json.dumps(job))

    def arguments(self):
        return ["run", str(self.inputs / "job.json")]

    def check_after_failure(self, expected):
        current = dict(self.published())
        before, after = dict(self.before), dict(expected)
        assert set(current) <= set(after), "unexpected row"
        assert all(value in (before.get(key), after[key]) for key, value in current.items())


class ParquetCase(Case):
    name = "parquet"

    def prepare(self):
        rows = "".join(row_text(number, "a") for number in range(1, ROWS + 1))
        (self.inputs / "columnar.jsonl").write_text(rows)

    def published(self):
        import pyarrow.parquet as parquet

        target = self.out / "rows.parquet"
        return parquet.read_table(target).to_pylist() if target.exists() else None

    def arguments(self):
        return ["parquet", str(self.inputs / "columnar.jsonl"), str(self.out)]

    def check_after_failure(self, expected):
        assert self.published() in (None, expected), "incomplete Parquet file was published"

    def resume(self, run, expected):
        if self.published() is None:
            super().resume(run, expected)


WIDE_HEADER = ("unused", "id", "keep", "name")


def selection_row(number):
    identity = "bad" if number % 700 == 0 else number
    name = "a" * 1000
    return f'x,{identity},{0 if number % 11 == 0 else 1},"{name}, quoted"\n'


def selection_plan(source, out):
    fields = ("id", "keep", "name")
    columns = [dict(field=f, alias=f, trim=False, required=True) for f in fields]
    kinds = dict(id=("integer", None), keep=("string", "1"), name=("string", None))
    rules = [dict(kind=kinds[f][0], casing="keep", fallback=None, equals=kinds[f][1])
             for f in fields]
    plan = dict(version=2, input=source, directory=str(out), format="csv", output="jsonl",
                columns=columns)
    return dict(plan=plan, header=True, rules=rules, source_columns=list(WIDE_HEADER))


def write_selection(path, numbers):
    path.write_text(",".join(WIDE_HEADER) + "\n" + "".join(map(selection_row, numbers)))


class SelectionCase(DirectoryCase):
    """A filtered column selection with rejected rows."""

    name = "selection"

    def prepare(self):
        source = self.inputs / "selection.csv"
        write_selection(source, range(1, ROWS + 1))
        plan = selection_plan(str(source), self.out)
        (self.inputs / "selection.json").write_text(json.dumps(plan))

    def arguments(self):
        return ["run", str(self.inputs / "selection.json")]


class RefreshCase(Case):
    """A first refresh of two partitions: the index is empty or complete, never partial."""

    name = "refresh"

    def prepare(self):
        sources = [self.inputs / "january.csv", self.inputs / "february.csv"]
        write_selection(sources[0], range(1, ROWS + 1))
        write_selection(sources[1], range(ROWS + 1, 2 * ROWS + 1))
        plan = dict(selection_plan("", self.out), partitions=[str(path) for path in sources])
        (self.inputs / "refresh.json").write_text(json.dumps(plan))

    def arguments(self):
        return ["refresh", str(self.inputs / "refresh.json")]

    def published(self):
        index = self.out / "generation.json"
        listed = json.loads(index.read_text())["partitions"] if index.exists() else []
        names = [f"{partition['directory']}/{kind}-{number}.jsonl" for partition in listed
                 for number in range(partition["parts"]) for kind in ("part", "reject")]
        files = {name: (self.out / name).read_bytes() for name in names}
        return dict(files, index=listed)

    def check_after_failure(self, expected):
        assert self.published() in ({"index": []}, expected), "a partial generation is visible"


CASES = [LegacyCase, PipelineCase, MultiPartCase, PackedMultiPartCase, SqliteExportCase,
         SqliteLoadCase, SqliteColumnLoadCase, SqliteJobCase, ParquetCase, SelectionCase,
         RefreshCase]
