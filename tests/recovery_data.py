"""Seeded source rows and their expected logical results, independent of the ETL code."""
import json
import random

WORDS = ["store", "street", "café", "naïve", "résumé", "€5", "☂", "𝔘𝔫𝔦", '"quoted"', "back\\slash", "a,b"]
TEXT = " ".join(random.Random(0).choices(WORDS, k=40_000))
KINDS = ["plain", "duplicate", "null_note", "empty_note", "malformed", "not_object",
         "null_name", "missing_note", "bad_score", "inactive"]
WEIGHTS = [850, 30, 30, 15, 15, 10, 15, 15, 10, 30]
LONG_NAME_EVERY = 500


def plan_for(source, directory):
    specs = [("id", "integer", True, None), ("name", "string", True, None),
             ("note", "string", False, None), ("score", "integer", True, None),
             ("active", "boolean", True, "true")]
    columns = [dict(field=field, alias=field, trim=True, required=required)
               for field, _, required, _ in specs]
    rules = [dict(kind=kind, casing="keep", fallback=None, equals=equals)
             for _, kind, _, equals in specs]
    plan = dict(version=2, input=str(source), directory=str(directory), format="jsonl",
                output="jsonl", columns=columns)
    return dict(plan=plan, header=False, rules=rules)


def pick_text(rng, shortest, longest):
    length = rng.randrange(shortest, longest)
    start = rng.randrange(len(TEXT) - length)
    return TEXT[start:start + length].strip() or "x"


def base_record(rng, position):
    is_long = rng.randrange(LONG_NAME_EVERY) == 0
    name = pick_text(rng, 8_000, 60_000) if is_long else pick_text(rng, 100, 800)
    return dict(id=position, name=f"  {name} ", note=pick_text(rng, 1, 40),
                score=rng.randrange(-10**12, 10**12), active=True,
                padding="x" * rng.randrange(2_000, 5_000))


def emitted(record):
    note = record["note"]
    return ("emit", dict(id=record["id"], name=record["name"].strip(),
                         note=None if note is None else note.strip(),
                         score=record["score"], active=True))


def shape_record(record, kind):
    if kind == "null_note":
        record["note"] = None
    if kind == "empty_note":
        record["note"] = ""
    if kind == "null_name":
        record["name"] = None
        return ("reject", "E_REQUIRED", 2)
    if kind == "missing_note":
        del record["note"]
        return ("reject", "E_MISSING", 3)
    if kind == "bad_score":
        record["score"] = "abc"
        return ("reject", "E_CAST", 4)
    if kind == "inactive":
        record["active"] = False
        return ("filter",)
    return emitted(record)


def make_row(rng, position):
    kind = rng.choices(KINDS, WEIGHTS)[0]
    if kind == "not_object":
        return b"[1,2]\n", ("reject", "E_OBJECT", 0), kind
    record = base_record(rng, position)
    outcome = shape_record(record, kind)
    text = json.dumps(record, ensure_ascii=False)
    if kind == "malformed":
        text, outcome = text[:-1], ("reject", "E_JSON", 0)
    ending = "\r\n" if rng.randrange(20) == 0 else "\n"
    return (text + ending).encode(), outcome, kind


def source_rows(seed, size_bytes):
    rng = random.Random(seed)
    written = 0
    position = 0
    previous = None
    while written < size_bytes:
        position += 1
        row = make_row(rng, position)
        if row[2] == "duplicate" and previous:
            row = previous
        previous = row if row[1][0] == "emit" else previous
        written += len(row[0])
        yield row[0], row[1]
