# Pilot protocol and release review

No pilot session has happened. Every observation below is empty on purpose. Do not fill it from guesses or from the authors' own runs.

## Purpose

Find out whether one person can turn a large export into a smaller, checked dataset on their own machine, and what stops them. It runs offline, on synthetic data, with the released executable and [the quickstart](quickstart.md).

## Before a session

- Ask for consent to note tasks, times, errors and requests for help. No recording of screens or files without separate consent.
- Never collect a participant's own data. The executable sends nothing and there is no telemetry to enable.
- Prepare a clean Linux x86-64 machine or virtual machine, the release archive and the files below in one directory.

```sh
python3 - <<'PY'
import random
rng = random.Random(1)
countries = ["no", "se", "vn", "NO", ""]
with open("orders-2026-01.csv", "w") as january, open("orders-2026-02.csv", "w") as february:
    for stream, start in ((january, 0), (february, 200_000)):
        stream.write("order_id,customer,email,country,status,currency,total,note\n")
        for number in range(start + 1, start + 200_001):
            total = "n/a" if number % 9973 == 0 else f"{rng.randrange(1, 99999) / 100:.2f}"
            status = rng.choice(["paid", "open", "refunded"])
            stream.write(f"{number},Customer {number},c{number}@example.com,"
                         f"{rng.choice(countries)},{status},NOK,{total},\"note, {number}\"\n")
PY
```

## Tasks

Give the goal, not the commands. Help only after the participant asks or stops for five minutes, and count it.

| Task | Done when |
| --- | --- |
| Import: run the example on a clean machine | The example output is on screen |
| Select: keep order, country, total and status from January | A plan that `validate` accepts |
| Preview before exporting | They can say what a row will look like |
| Filter to paid orders and uppercase the country | The preview shows only paid orders |
| Export January | Exit code 0 or 3 and the output located |
| Inspect rejects | They can name the row and the cause without opening the source blindly |
| Interrupt and resume | The same command finishes the job after Ctrl-C |
| Refresh: add February without redoing January | The report shows one reused and one added partition |

A filter applies only to a column that is also written, so `status` stays in the output. Note whether participants expect to filter on a column they drop.

## Observations

One row per task and participant, filled during a consented session.

| Participant | Task | Completed | Minutes | Errors seen | Help given | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | | |

## Deciding on a local interface

A thin interface over the same plan and command line is worth prototyping only if participants fail or need help mainly because of writing plans or using a terminal. It must not add a second engine or checkpoint format. No sessions have happened, so nothing justifies it yet.

## Paid value: evidence so far

| Candidate | Evidence of need | Before building it, define | Support cost and risk |
| --- | --- | --- | --- |
| Saved workflows | None | Where definitions live and how they change with the engine | Compatibility of saved plans across releases |
| Scheduling | None | Overlap protection, retries, visible failure history | Silent failures on a machine that sleeps |
| Folder monitoring | None | Detection of incomplete files and of replaced history | Processing a half-written file |
| Desktop interface | None | The observations above | A second surface to document and support |
| Another platform | None, see [platforms](platforms.md) | Recovery evidence on that system | Each platform repeats qualification |

Unmet needs, willingness to pay, price and packaging are unknown. They are the owner's decisions after sessions, not results of this document.

## Release review checklist

Internal. It does not authorize a release: publishing needs an explicit request.

- [ ] Version, changelog and release notes written, and every performance claim linked to a raw result with its machine and limits.
- [ ] CI and the release workflow passed on the commit to be tagged: unit, integration, connector, upgrade, recovery, disk-full and smoke.
- [ ] Compatibility: plans and checkpoints of the previous release still resume, or the notes say which do not and why.
- [ ] Upgrade and rollback steps in the notes, tried on a copy of a job from the previous release.
- [ ] Privacy: diagnostics, progress and reports hold no row content. No network calls beyond the connectors a plan names.
- [ ] Dependency notices and licenses match what is linked into the executable.
- [ ] `SHA256SUMS` published with the archive and the archive verified after download.
- [ ] Limitations in the README match what was not tested.
