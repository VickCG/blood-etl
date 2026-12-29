#!/usr/bin/env bash
# Build the release archive and SHA256SUMS from an already built executable.
# Usage: scripts/package_release.sh VERSION BINARY OUTPUT_DIR
set -euo pipefail

if [[ $# -ne 3 ]]; then
    echo "usage: $0 VERSION BINARY OUTPUT_DIR" >&2
    exit 2
fi

version=$1
binary=$2
output=$3
root=$(cd "$(dirname "$0")/.." && pwd)
name="blood-etl-$version-linux-x86_64-v3"

if ! grep -q "^## ${version#v} " "$root/CHANGELOG.md"; then
    echo "CHANGELOG.md has no section for ${version#v}" >&2
    exit 1
fi

staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
mkdir -p "$staging/$name/examples/typed-stores" "$staging/$name/examples/wide-selection" \
    "$staging/$name/docs" "$output"

install -m 755 "$binary" "$staging/$name/blood-etl"
for document in LICENSE NOTICE THIRD-PARTY-NOTICES.md README.md CHANGELOG.md; do
    install -m 644 "$root/$document" "$staging/$name/$document"
done
for example in typed-stores/plan.yaml typed-stores/stores.csv \
    wide-selection/plan.yaml wide-selection/orders.csv; do
    install -m 644 "$root/examples/$example" "$staging/$name/examples/$example"
done
for document in quickstart.md refresh.md typed-pipelines.md unified-pipeline.md; do
    install -m 644 "$root/docs/$document" "$staging/$name/docs/$document"
done

epoch=$(git -C "$root" log -1 --format=%ct)
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$epoch" \
    -C "$staging" -cf - "$name" | gzip -n -9 >"$output/$name.tar.gz"
(cd "$output" && sha256sum "$name.tar.gz" >SHA256SUMS)
cat "$output/SHA256SUMS"
