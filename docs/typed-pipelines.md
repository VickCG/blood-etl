# Typed pipelines (experimental)

Run the following from the repository root on Linux with Blood 0.0.25. The executable reads JSON and YAML plans and runs without Python. The typed integration tests require Python 3.

```sh
work=$(mktemp -d)
blood pkg fetch
blood test
blood build --release -o "$work/blood-etl"
python3 tests/typed_test.py "$work/blood-etl"
cp examples/typed-stores/plan.yaml examples/typed-stores/stores.csv "$work/"
cd "$work"
mkdir out
./blood-etl validate plan.yaml
./blood-etl run plan.yaml
./blood-etl inspect out
cat out/part-0.jsonl
```

The result is one row, `{"store":"ABC","price":1.25,"active":true}`. The second row increments filtered. Run the same plan again to verify completed parts.

## Contract

See [the complete example](../examples/typed-stores/plan.yaml). A plan path ending in .yaml or .yml is read as YAML, any other path as JSON. The outer object contains plan, header and rules. Use version 2 inside plan. The six fields inside plan follow the [original contract](pipelines.md) with JSONL output only, plain or [compressed](pipelines.md#compressed-output). Rules correspond to columns by index. Limit plans to 16 KiB. Paths resolve against the working directory.

- Set header explicitly. With CSV and header enabled, the first logical record must contain exactly the configured field names once each, in any order. Header names are case sensitive. Header validation occurs on run. Row numbers exclude the header. With header disabled CSV remains positional. JSONL requires header false.
- Each rule specifies kind (string, integer, float, decimal or boolean), casing (keep, upper or lower), fallback and equals. Use keep for non-string columns. Use JSON null to disable fallback or equals. Otherwise supply a string literal to cast, including quoted numeric or boolean values in YAML.
- Missing JSON fields use fallback or reject with E_MISSING. Explicit null remains null unless required. Empty strings are distinct from missing and null. Arrays and objects are rejected. CSV cells start as strings. Numeric and boolean JSON tokens are read as text before conversion.
- Trim runs before the required check. Required rejects null or empty values. Integer uses signed 64-bit conversion. Float uses binary64 and can round decimals. Decimal writes the digits exactly as read, as a JSON number. It accepts an optional minus sign, digits and an optional fraction, up to 38 digits in all, and refuses exponents, a plus sign, leading zeros, spaces and separators. Readers that parse JSON numbers as binary floating point lose that precision. An equals filter compares the written digits, so 1.5 does not match 1.50. Boolean accepts true and false only. Invalid casts reject the row. Casing applies to strings.
- Enabled equals checks compare encoded values after conversion and casing. Use normalized filter literals. All checks must pass. A failed cast takes precedence over filtering. No expression evaluator runs user code.
- A typed reject is a JSON object with row, code and one-based configured column (zero for record-level failures). It contains no raw input. Exit 3 indicates completed output with rejects. Emitted rows equal rows minus rejected minus filtered.
- YAML plans use the official Blood yaml package with YAML 1.2 scalars. Duplicate keys, anchors, explicit tags, floats, multiple documents, more than 12 nesting levels and oversized input fail with E_PLAN. Unquoted yes, no, on, off and dates are strings, so a boolean setting needs true or false. Quote string literals to avoid implicit scalar conversion.

## State and compatibility

Typed jobs use manifest version 3. Its integrity check includes the filter count. Start a new output directory for any plan change. Restart verifies the original header, previously published parts and saved source identity, then resumes at the byte cursor. A part closes after about 16 MiB of output or 128 MiB of input to bound replay for heavily filtered jobs. One logical record may cross a threshold.

The [original string pipeline](pipelines.md) keeps manifest version 2. Readers accept older v2 manifests without filtered and treat that count as zero. The legacy two-path invocation is unchanged.

## Full-width smoke benchmark

From the repository root, run `python3 benchmarks/projection_benchmark.py /path/to/blood-etl --full` with 5 GiB free, GNU time and systemd user scopes. One Ubuntu virtual machine run of the v1 string pipeline read and wrote 2 GiB in 78.20 s (26.19 MiB/s input throughput). GNU time reported 3,328 KiB peak process RSS. The scope requested CPUQuota=100%, MemoryMax=512M and MemorySwapMax=0. The script verified all 524,288 identical 4 KiB JSONL records across 2,048 parts after timing. The measurement excludes fixture generation, verification, cgroup cache use and typed conversion costs. It is a single synthetic run.
