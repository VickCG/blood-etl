"""Measure the B01-B08 workloads of one or more builds and check every output byte.

Needs Linux with systemd user scopes, GNU time and passwordless sudo to drop the page cache.
"""

import argparse
import hashlib
import json
import random
import shutil
import statistics
import subprocess
from pathlib import Path

FIELDS = ("id", "name", "city", "status", "amount", "created", "active", "note")
CITIES = ("Oslo", "Hanoi", "Lisbon", "Hà Nội")
CSV_ROW_BYTES = 200
FLUSH_ROWS = 4096
KEEP = dict(kind="string", casing="keep", fallback=None, equals=None)

WORKLOADS = {
    "b01-csv-csv": dict(source="csv", output="csv"),
    "b02-csv-jsonl": dict(source="csv", output="jsonl"),
    "b03-jsonl-jsonl": dict(source="jsonl", output="jsonl"),
    "b04-filter": dict(source="csv", output="jsonl", rules=dict(status=dict(equals="active"))),
    "b05-trim": dict(source="csv", output="jsonl", trim=("name", "city")),
    "b07-cast": dict(source="csv", output="jsonl",
                     rules=dict(id=dict(kind="integer"), amount=dict(kind="decimal"),
                                active=dict(kind="boolean"))),
    "b08-multi": dict(source="csv", output="jsonl", trim=("name",),
                      rules=dict(id=dict(kind="integer"), amount=dict(kind="decimal"),
                                 city=dict(casing="upper"), status=dict(equals="active"))),
    "z02-csv-jsonl-zstd": dict(source="csv", output="jsonl.zst"),
    "read-only": dict(source="csv", output="jsonl", rules=dict(status=dict(equals="none"))),
}


def make_row(index, rng):
    values = [
        str(1_000_000_000 + index), "  Ada Lovelace  ", CITIES[index % len(CITIES)],
        "active" if index % 2 else "closed", f"{rng.randrange(1, 99_999)}.{index % 100:02}",
        "2026-12-29T00:00:00Z", "true" if index % 3 else "false", "",
    ]
    used = len(",".join(values).encode()) + 1
    values[-1] = "".join(rng.choices("abcdefghijklmnopqrstuvwxyz ", k=8)) * 24
    values[-1] = values[-1][:max(CSV_ROW_BYTES - used, 1)]
    return values


def json_line(pairs):
    text = json.dumps(dict(pairs), ensure_ascii=False, separators=(",", ":"))
    return text + "\n"


def typed_value(value, rule):
    if rule.get("casing") == "upper":
        value = value.upper()
    if rule.get("kind") in ("integer", "decimal", "boolean"):
        return value
    return json.dumps(value, ensure_ascii=False)


def expected_line(values, spec):
    trimmed = [v.strip() if f in spec.get("trim", ()) else v for f, v in zip(FIELDS, values)]
    if spec["output"] == "csv":
        return ",".join('"' + v.replace('"', '""') + '"' for v in trimmed) + "\n"
    rules = spec.get("rules")
    if rules is None:
        return json_line(zip(FIELDS, trimmed))
    for field, value in zip(FIELDS, trimmed):
        expected = rules.get(field, {}).get("equals")
        if expected is not None and value != expected:
            return ""
    members = (f'"{f}":{typed_value(v, rules.get(f, {}))}' for f, v in zip(FIELDS, trimmed))
    return "{" + ",".join(members) + "}\n"


def csv_line(values):
    return ",".join(values) + "\n"


def jsonl_line(values):
    return json_line(zip(FIELDS, values))


ENCODERS = dict(csv=csv_line, jsonl=jsonl_line)


class Dataset:
    def __init__(self, names):
        self.digests = {name: hashlib.sha256() for name in names}
        self.emitted = dict.fromkeys(names, 0)

    def add(self, streams, rows):
        for source, stream in streams.items():
            stream.write("".join(map(ENCODERS[source], rows)).encode())
        for name, digest in self.digests.items():
            lines = [expected_line(row, WORKLOADS[name]) for row in rows]
            digest.update("".join(lines).encode())
            self.emitted[name] += sum(1 for line in lines if line)

    def expected(self):
        return {name: dict(sha256=digest.hexdigest(), rows=self.emitted[name])
                for name, digest in self.digests.items()}


def write_inputs(root, size_mb, dataset, sources):
    rows = size_mb * 1_000_000 // CSV_ROW_BYTES
    rng = random.Random(size_mb)
    streams = {source: (root / f"input.{source}").open("wb") for source in sources}
    try:
        for start in range(0, rows, FLUSH_ROWS):
            batch = [make_row(i, rng) for i in range(start, min(start + FLUSH_ROWS, rows))]
            dataset.add(streams, batch)
    finally:
        for stream in streams.values():
            stream.close()
    return rows


def generate(root, size_mb, names):
    meta_path = root / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else dict(expected={})
    missing = [name for name in names if name not in meta["expected"]]
    if not missing:
        return meta
    written = {WORKLOADS[name]["source"] for name in meta["expected"]}
    needed = {WORKLOADS[name]["source"] for name in missing}
    dataset = Dataset(missing)
    meta["rows"] = write_inputs(root, size_mb, dataset, needed - written)
    meta["expected"].update(dataset.expected())
    meta_path.write_text(json.dumps(meta))
    return meta


def plan_for(spec, source, out):
    columns = [dict(field=f, alias=f, trim=f in spec.get("trim", ()), required=True)
               for f in FIELDS]
    plan = dict(version=1, input=str(source), directory=str(out), format=spec["source"],
                output=spec["output"], columns=columns)
    if "rules" not in spec:
        return plan
    plan["version"] = 2
    rules = [dict(KEEP, **spec["rules"].get(f, {})) for f in FIELDS]
    return dict(plan=plan, header=False, rules=rules)


def read_part(path):
    if path.suffix != ".zst":
        return path.read_bytes()
    return subprocess.run(["zstd", "-dc", str(path)], capture_output=True, check=True).stdout


def output_digest(out, extension):
    digest = hashlib.sha256()
    parts = out.glob(f"part-*.{extension}")
    for path in sorted(parts, key=lambda p: int(p.name.split("-")[1].split(".")[0])):
        digest.update(read_part(path))
    return digest.hexdigest()


def run_once(binary, case):
    out = case["work"] / "out"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    plan = case["work"] / "plan.json"
    plan.write_text(json.dumps(plan_for(case["spec"], case["source"], out)))
    subprocess.run("sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null",
                   shell=True, check=True)
    command = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=512M",
               "-p", "MemorySwapMax=0", "-p", "CPUQuota=100%",
               "/usr/bin/time", "-f", "%e %U %S %M", str(binary), "run", str(plan)]
    proc = subprocess.run(command, capture_output=True, text=True, check=True)
    wall, user, system, rss = proc.stderr.split()[-4:]
    state = json.loads(proc.stdout)
    digest = output_digest(out, case["spec"]["output"])
    shutil.rmtree(out)
    is_correct = (digest == case["expected"]["sha256"] and state["rejected"] == 0
                  and state["rows"] - state["filtered"] == case["expected"]["rows"])
    return dict(wall=float(wall), user=float(user), sys=float(system), rss_kib=int(rss),
                correct=is_correct)


def summarize(name, label, taken):
    walls = sorted(sample["wall"] for sample in taken)
    size_mb = taken[0]["input_bytes"] / 1_000_000
    median = statistics.median(walls)
    return dict(workload=name, binary=label, wall=median, wall_min=walls[0], wall_max=walls[-1],
                mb_per_second=round(size_mb / max(median, 0.001), 1),
                cpu=round(statistics.median(s["user"] + s["sys"] for s in taken), 2),
                rss_kib=max(s["rss_kib"] for s in taken),
                correct=all(s["correct"] for s in taken), runs=taken)


def measure_workload(name, binaries, settings):
    spec = WORKLOADS[name]
    source = settings["data"] / f"input.{spec['source']}"
    case = dict(spec=spec, source=source, work=settings["work"],
                expected=settings["meta"]["expected"][name])
    samples = {binary: [] for binary in binaries}
    for run in range(settings["runs"]):
        shift = run % len(binaries)
        for binary in binaries[shift:] + binaries[:shift]:
            sample = run_once(binary, case)
            sample["input_bytes"] = source.stat().st_size
            samples[binary].append(sample)
    return [summarize(name, binary.name, taken) for binary, taken in samples.items()]


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", type=Path)
    parser.add_argument("--size-mb", type=int, default=100)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--work", type=Path, default=Path.cwd() / "suite-work")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--workload", action="append", choices=sorted(WORKLOADS))
    return parser.parse_args()


def main():
    args = parse_arguments()
    names = args.workload or list(WORKLOADS)
    data = args.work.resolve() / f"data-{args.size_mb}"
    data.mkdir(parents=True, exist_ok=True)
    settings = dict(data=data, work=args.work.resolve(), runs=args.runs,
                    meta=generate(data, args.size_mb, names))
    binaries = [binary.resolve() for binary in args.binaries]
    for binary in binaries:
        print(f"{binary.name}: {binary.stat().st_size / 1_048_576:.2f} MiB")

    results = []
    print("workload binary wall_s (min-max) MB/s cpu_s rss_kib correct")
    for name in names:
        for row in measure_workload(name, binaries, settings):
            results.append(row)
            print(row["workload"], row["binary"], row["wall"],
                  f"({row['wall_min']}-{row['wall_max']})", row["mb_per_second"], row["cpu"],
                  row["rss_kib"], row["correct"], flush=True)
        if args.report:
            args.report.write_text(json.dumps(results, indent=1))
    if not all(row["correct"] for row in results):
        raise SystemExit("Output differs from the expected rows")


if __name__ == "__main__":
    main()
