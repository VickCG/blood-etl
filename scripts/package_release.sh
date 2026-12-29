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
mkdir -p "$staging/$name/examples/typed-stores" "$output"

install -m 755 "$binary" "$staging/$name/blood-etl"
for document in LICENSE NOTICE THIRD-PARTY-NOTICES.md README.md CHANGELOG.md; do
    install -m 644 "$root/$document" "$staging/$name/$document"
done
for example in plan.yaml stores.csv; do
    install -m 644 "$root/examples/typed-stores/$example" "$staging/$name/examples/typed-stores/$example"
done

epoch=$(git -C "$root" log -1 --format=%ct)
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$epoch" \
    -C "$staging" -cf - "$name" | gzip -n -9 >"$output/$name.tar.gz"
(cd "$output" && sha256sum "$name.tar.gz" >SHA256SUMS)
cat "$output/SHA256SUMS"
