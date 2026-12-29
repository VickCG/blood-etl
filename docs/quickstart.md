# Quickstart

Pick columns from a CSV export, clean them, filter rows and write JSONL, on Linux x86-64 with the released executable. No other tool is needed. `preview` and `--progress` are not in releases up to v0.1.0-alpha.2.

Run the steps from the directory of the unpacked archive or of a checkout with the executable at its root. Paths may contain spaces and non-ASCII characters.

## 1. Set up a job

```sh
job=$(mktemp -d)
cp examples/wide-selection/plan.yaml examples/wide-selection/orders.csv "$job/"
cp blood-etl "$job/"
cd "$job"
mkdir out
```

The output directory must exist and be empty. [The plan](../examples/wide-selection/plan.yaml) keeps four of the eight columns of `orders.csv` and the rows whose status is `paid`. Paths in a plan resolve against the directory you run from.

## 2. Check and preview

```sh
./blood-etl validate plan.yaml
./blood-etl preview plan.yaml
```

`preview` prints up to 10 output rows and the codes of rejected rows without writing anything. The rows are your data: treat the output as you treat the file. When it stops at a limit, it says so and has not checked the rows after it.

## 3. Export

```sh
./blood-etl run plan.yaml --progress
cat out/part-0.jsonl
```

The result is one JSON line on standard output. Progress goes to standard error: bytes processed, bytes committed, rows and an estimate once there is enough to estimate from. Large exports write `part-0.jsonl`, `part-1.jsonl` and so on, to be read in numeric order.

## 4. Fix a bad plan

A plan with a mistake fails before anything is written:

```sh
sed 's/casing: upper/casing: uper/' plan.yaml > broken.yaml
./blood-etl validate broken.yaml
```

```text
E_PLAN: invalid pipeline
hint: the plan is missing, unreadable, over 16 KiB or breaks the contract
```

Compare the plan with [the typed contract](typed-pipelines.md#contract). Allowed casings are `keep`, `upper` and `lower`.

## 5. Find rejected rows

```sh
mkdir bad
printf 'order_id,customer,email,country,status,currency,total,note\n1,A,a,no,paid,NOK,oops,\n' > orders.csv
sed 's/directory: out/directory: bad/' plan.yaml > bad.yaml
./blood-etl run bad.yaml
cat bad/reject-0.jsonl
```

The run exits with 3 and the reject file holds `{"row":1,"code":"E_CAST","column":3}`: the first data row, and the third column of the plan. It never holds the row itself.

## 6. Interrupt and resume

Press Ctrl-C, or let the machine run out of space, then run the same command again. The job continues from the last committed part and the published files are the same as from an uninterrupted run.

A run that cannot continue says why in a `hint:` line:

| Hint starts with | Cause | What to do |
| --- | --- | --- |
| `a file could not be used` | Missing input or output directory, permissions, full disk, another run | Fix it and run the same command |
| `the input, plan or checkpoint` | Something changed since the run started | Restore it, or start again in a new empty directory |
| `the input or checkpoint is not valid UTF-8` | The data is not UTF-8 | Convert the source, then use a new empty directory |

Keep the plan, the input and the output directory together. A copy of the input is a new file and is refused.

## Next

[Add monthly files without rebuilding history](refresh.md), [load a database](unified-pipeline.md) or read [the limits](../README.md#limitations).
