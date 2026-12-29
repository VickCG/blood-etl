# Refreshing monthly files (experimental)

`refresh` adds new files to an export without transforming the old ones again. It is for partitions that never change once written, such as one export per month. A single growing file is not supported: use `run` for one finite file.

## Example

Run from the repository root with the executable there.

```sh
work=$(mktemp -d)
cd "$work"
mkdir sales
printf 'id,total\n1,10.00\n2,12.50\n' > 2026-01.csv
printf 'id,total\n3,7.25\n' > 2026-02.csv
cat > plan.json <<'JSON'
{
  "partitions": ["2026-01.csv"],
  "plan": {
    "version": 2, "input": "", "directory": "sales", "format": "csv", "output": "jsonl",
    "columns": [
      {"field": "id", "alias": "id", "trim": true, "required": true},
      {"field": "total", "alias": "total", "trim": true, "required": true}
    ]
  },
  "header": true,
  "rules": [
    {"kind": "integer", "casing": "keep", "fallback": null, "equals": null},
    {"kind": "decimal", "casing": "keep", "fallback": null, "equals": null}
  ]
}
JSON
"$OLDPWD/blood-etl" refresh plan.json
sed 's/\["2026-01.csv"\]/["2026-01.csv", "2026-02.csv"]/' plan.json > plan-february.json
"$OLDPWD/blood-etl" refresh plan-february.json
```

The first refresh reports `"reused":0,"added":1`. The second reports `"reused":1,"added":1` and transforms only February. Running it again changes nothing.

## Plan

A collection is a [typed plan](typed-pipelines.md) with two differences:

- `partitions`, a fourth member of the outer object, lists 1–512 files in order. Paths resolve against the working directory. The 16 KiB plan limit still applies.
- `plan.input` must be `""`.

`plan.directory` holds the collection. It must exist and be empty before the first refresh. `header`, `rules` and [`source_columns`](typed-pipelines.md#selecting-columns-from-a-wider-csv) work as in a single-file run, and every partition must satisfy the same header. `validate` checks a collection plan. `run` and `preview` refuse it, and earlier releases refuse it with `E_PLAN`.

## What is reused

Every refresh reads every listed file completely and compares a BLAKE3 digest of its content. Names, sizes and timestamps are never taken as proof. A file rewritten with the same content is reused. It also checks the committed output of each reused partition.

The list may only grow at its end. These are refused with exit code 1, and the published result stays as it was:

| Code | The list or plan has |
| --- | --- |
| `E_PARTITION_CHANGED` | A published partition with different content |
| `E_PARTITION_ORDER` | A published partition renamed, moved or replaced by another name |
| `E_PARTITION_REMOVED` | Fewer partitions than published |
| `E_PARTITION_DUPLICATE` | A path or identical content twice, even two files holding only a header |
| `E_PLAN_CHANGED` | Different columns, rules, options or output format |

A collection that lost its `generation.json` is refused with `E_PIPELINE`; it is never rebuilt silently. To change or remove history, refresh into a new empty directory.

## Result

```json
{"generation":2,"partitions":2,"reused":1,"added":1,"rows":3,"rejected":0,"filtered":0,
 "verified_input_bytes":39,"verified_output_bytes":46,"transformed_bytes":16,"written_bytes":24,
 "complete":true}
```

| Field | Meaning |
| --- | --- |
| `generation` | Number of the published index. It rises only when partitions are added |
| `rows`, `rejected`, `filtered` | Totals over all partitions |
| `verified_input_bytes` | Source bytes read to check identity, all partitions |
| `verified_output_bytes` | Committed output bytes of reused partitions that were checked |
| `transformed_bytes`, `written_bytes` | Source bytes transformed and output bytes written by this refresh |

Exit code 3 means the collection holds rejected rows.

## Reading the output

Read `generation.json` in the collection directory. It lists the partitions in order, each with its `directory`, `parts` count and row counts. The list is empty while the first refresh is unfinished. Concatenate `part-0` to `part-(parts - 1)` of each directory in that order. Reject row numbers count from the start of their partition. Ignore directories the index does not list.

```sh
python3 -c 'import json; [print(f"sales/{p["directory"]}/part-{n}.jsonl") for p in json.load(open("sales/generation.json"))["partitions"] for n in range(p["parts"])]'
```

## Interruption and cleanup

After a crash or a full disk, run the same command again. An unfinished partition resumes like a single-file run, and the previous index stays readable until the new one is complete. The same limits apply as for `run`: one writer, a trusted local file system, files that do not change during the refresh.

Nothing is deleted automatically. A partition file that is replaced while its staging is unfinished leaves a directory under `partitions/` that no index lists. You may delete such directories while no refresh is running.

The [engineering guide](engineering.md#decision-refresh-a-list-of-immutable-files-by-content) records the format and the alternatives.
