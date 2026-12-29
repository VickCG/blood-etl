#!/usr/bin/env bash
# Render the landing page. Usage: build.sh [OUTPUT_DIR], with BLOOD naming the compiler.
set -euo pipefail

site=$(cd "$(dirname "$0")" && pwd)
blood=${BLOOD:-blood}
output=${1:-$site/dist}
mkdir -p "$output"
output=$(cd "$output" && pwd)

staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
cd "$site"
"$blood" pkg fetch
"$blood" build --release -o "$staging/render"
"$staging/render" >"$staging/index.html"
cp assets/site.css assets/site.js assets/favicon.svg "$staging/"

for file in index.html site.css site.js favicon.svg; do
    mv "$staging/$file" "$output/$file"
done
echo "Built $output"
