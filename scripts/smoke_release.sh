#!/usr/bin/env bash
# Install the release archive as a new user would and run the bundled example.
# Usage: scripts/smoke_release.sh DIRECTORY_WITH_ARCHIVE_AND_SHA256SUMS
set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "usage: $0 DIRECTORY" >&2
    exit 2
fi

assets=$(cd "$1" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

(cd "$assets" && sha256sum -c SHA256SUMS)
tar -xzf "$assets"/blood-etl-*-linux-x86_64-v3.tar.gz -C "$work"
cd "$work"/blood-etl-*/examples/typed-stores

mkdir out
../../blood-etl validate plan.yaml
../../blood-etl run plan.yaml
expected='{"store":"ABC","price":1.25,"active":true}'
actual=$(cat out/part-0.jsonl)
if [[ "$actual" != "$expected" ]]; then
    echo "unexpected output: $actual" >&2
    exit 1
fi
../../blood-etl inspect out
echo "PASS: the release archive installs and runs the example"
