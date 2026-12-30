"""Synthetic version 2 processing periods, their reader and a minimal consumer of ready intents."""
import json

from delivery_data import (MAX_METADATA_BYTES, check_listed_only, checked_bytes, parse,
                           publish, read_lines, sha256)
from policy_data import POLICY, bound_file, build_policy_attempt, check_policy_identity

STREAMS = ["candidates", "rejected", "duplicates", "changes", "matches", "review", "ready"]
WORKSPACE = "pilot"
SOURCE = "sample-tea-vn"

QUALITY = dict(max_decline_percent=20, max_reject_percent=1, min_gps_percent=None,
               minimum_retained_percent=50, minimum_first_records=None,
               hold_if_all_gps_lost=True)

COMPARISON = """\
comparison:
  key: sourceRecordId
  fields: [countryCode, name, address, latitude, longitude, division]
  on_missing: propose_unlist
  on_conflict: hold
  on_missing_location: retain_and_hide_if_address_changed
"""

MATCHING = """\
matching:
  name_weight_bp: 4000
  address_weight_bp: 6000
  suggest_bp: 7500
  review_bp: 4500
  close_margin_bp: 1000
  far_meters: 500
  action: suggest_only
  address:
    version: street-1
    abbreviations: {p: phuong, q: quan, tp: thanh pho, dc: "", dchi: ""}
    numbered_prefixes: {p: phuong, q: quan}
    house_number_words: [so]
    unit_words: [tang, lau, kiot, ki ot, kiosk, gian, quay, lo]
"""


def policy_text(matching=False, **thresholds):
    quality = {**QUALITY, **thresholds}
    lines = "".join(f"  {name}: {json.dumps(value)}\n" for name, value in quality.items())
    text = POLICY + "quality:\n" + lines + COMPARISON
    return text + MATCHING if matching else text


def json_lines(records):
    text = "".join(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
                   for record in records)
    return text.encode()


def build_period(root, name, rows, **options):
    """A processing attempt. `state` is the consumer's approved state, None for a first import."""
    state = options.pop("state", None)
    decisions = options.pop("decisions", None)
    matching = options.pop("matching", False)
    thresholds = options.pop("thresholds", {})
    policy = options.pop("policy", None) or policy_text(matching, **thresholds)
    attempt = build_policy_attempt(root, name, rows, policy=policy, **options)
    if state is not None and state["revision"]:
        data = json_lines(baseline_lines(state))
        attempt.job["baseline"] = dict(id=f"approved-{state['revision']}",
                                       revision=state["revision"],
                                       **bound_file(attempt, "baseline.jsonl", data))
    if decisions:
        data = json_lines(decisions)
        attempt.job["decisions"] = dict(revision=len(decisions),
                                        **bound_file(attempt, "decisions.jsonl", data))
    attempt.write_job(attempt.job)
    return attempt


def decision(subject, fingerprint, verdict="approve", reasons=(), **changes):
    record = dict(id=f"d-{subject}-{verdict}", workspaceId=WORKSPACE, sourceId=SOURCE,
                  subject=subject, fingerprint=fingerprint, verdict=verdict,
                  policyVersion="review-1", reasons=list(reasons), revoked=False)
    record.update(changes)
    return record


def empty_state():
    return dict(revision=0, stores={})


def baseline_lines(state):
    return [dict(entry, revision=state["revision"])
            for _, entry in sorted(state["stores"].items(), key=lambda item: item[0].encode())]


STORED = dict(name="name", normalizedName="normalized_name", addressLine="address_line",
              countryCode="country_code", latitude="latitude", longitude="longitude",
              locationOrigin="location_origin", isLocationHidden="is_location_hidden",
              cityCode="city_code", wardCode="ward_code")


def stored_entry(entity_key, intent):
    values = intent["values"]
    return dict(entityKey=entity_key, sourceRecordId=intent["source_record_id"],
                evidenceRef=intent["evidence"]["after"], listed=values["listed"],
                status=values["status"], observed=values["observed"],
                stored={name: values[source] for name, source in STORED.items()},
                rowHash=values["row_hash"])


def apply_intent(stores, intent):
    key = intent["source_record_id"]
    current = stores.get(key)
    expected = intent["expected"]
    found = (current and current["listed"], current and current["rowHash"])
    assert found == (expected["listed"], expected["row_hash"]), ("stale intent", intent)
    if intent["kind"] == "unlist":
        assert intent["values"] == {"listed": False}
        stores[key] = dict(current, listed=False)
        return
    assert (intent["kind"] == "create") == (current is None), intent
    entity_key = current["entityKey"] if current else f"store-{key}"
    stores[key] = stored_entry(entity_key, intent)


def applied(state, bundle):
    """The next approved state after a consumer applies every ready intent of a passed period."""
    assert bundle["quality"]["status"] == "pass", bundle["quality"]
    stores = dict(state["stores"])
    for intent in bundle["streams"]["ready"]:
        assert intent["expected"]["baseline_revision"] == (state["revision"] or None), intent
        apply_intent(stores, intent)
    return dict(revision=state["revision"] + 1, stores=stores)


def read_streams(root, entries):
    streams = {name: [] for name in STREAMS}
    ordinals = {name: 0 for name in STREAMS}
    for entry in entries:
        name = entry["stream"]
        ordinals[name] += 1
        assert entry["ordinal"] == ordinals[name], ("ordinal gap", entry)
        assert entry["path"] == f"{name}/part-{ordinals[name]:06}.jsonl", ("bad path", entry)
        records = read_lines(checked_bytes(root, entry))
        assert len(records) == entry["rows"], ("row count differs", entry)
        streams[name].extend(records)
    return streams


def check_totals(bundle):
    summary, streams, quality = bundle["summary"], bundle["streams"], bundle["quality"]
    counts = summary["counts"]
    assert counts["input"] == counts["valid"] + counts["rejected"] + counts["filtered"]
    assert len(streams["candidates"]) == counts["valid"]
    assert len(streams["rejected"]) == counts["rejected"]
    tally = summary["comparison"]
    compared = sum(tally[name] for name in ("added", "changed", "unchanged", "conflict"))
    assert compared == tally["unique_keys"], tally
    assert len(streams["duplicates"]) == tally["duplicate_members"]
    assert [total["stream"] for total in summary["streams"]] == STREAMS
    for total in summary["streams"]:
        assert total["rows"] == len(streams[total["stream"]]), total
    operations = sum(summary["operations"].values())
    held = quality["status"] == "hold"
    assert bool(quality["reasons"]) == held, quality
    assert len(streams["ready"]) == (0 if held else operations), "a held period has ready rows"


def read_processing(attempt):
    root = attempt.directory / "delivery"
    manifest_bytes = (root / "manifest.json").read_bytes()
    assert len(manifest_bytes) <= MAX_METADATA_BYTES
    manifest = parse(manifest_bytes)
    check_policy_identity(attempt, manifest)
    assert manifest["contract_version"] == "2.1"

    files = manifest["files"]
    index = checked_bytes(root, files["parts"])
    entries = read_lines(index) if index else []
    bundle = dict(manifest=manifest, quality=parse(checked_bytes(root, files["quality"])),
                  summary=parse(checked_bytes(root, files["summary"])),
                  streams=read_streams(root, entries), manifest_sha256=sha256(manifest_bytes))
    check_listed_only(root, entries)
    check_totals(bundle)
    return bundle


def bound_lines(attempt, name):
    bound = attempt.job.get(name)
    if not bound:
        return []
    return [parse(line) for line in (attempt.directory / bound["path"]).read_bytes().splitlines()]


def check_key_sets(attempt, bundle):
    """Reconcile prior and current keys from the files, without the summary's counts."""
    prior = {entry["sourceRecordId"]: entry["listed"]
             for entry in bound_lines(attempt, "baseline")}
    current = {line["candidate"]["sourceRecordId"] for line in bundle["streams"]["candidates"]}
    classes = {key: entry["classification"] for key, entry in changes(bundle).items()}
    listed = {key for key, is_listed in prior.items() if is_listed}
    missing = {key for key, value in classes.items() if value == "MISSING"}
    assert missing == listed - current, missing
    added = {key for key, value in classes.items() if value == "ADDED"}
    assert added <= current - listed, ("a returning or new key only", added)
    assert all(classes[key] == "CONFLICT" for key in current - prior.keys() - added), classes


def process(binary, attempt, code=0):
    result = publish(binary, attempt, code=code)
    bundle = read_processing(attempt)
    assert result["quality_status"] == bundle["quality"]["status"]
    assert result["manifest_sha256"] == bundle["manifest_sha256"]
    check_key_sets(attempt, bundle)
    return bundle


def intents(bundle):
    return {entry["source_record_id"]: entry for entry in bundle["streams"]["ready"]}


def changes(bundle):
    return {entry["source_record_id"]: entry for entry in bundle["streams"]["changes"]}


def cases(bundle, kind="entity"):
    return {entry["subject"]: entry for entry in bundle["streams"]["review"]
            if entry["kind"] == kind}


def approve_period(bundle):
    quality = bundle["quality"]
    return decision("period", quality["authorization_fingerprint"], reasons=quality["reasons"])

