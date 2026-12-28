#!/bin/sh
set -eu
cd "$(dirname "$0")"
version=$(cat compiler.version)
case "$(blood --version)" in
  "blood $version "*) ;;
  *) echo "Expected Blood $version" >&2; exit 1 ;;
esac
out=$(mktemp -d)
trap 'rm -f "$out/probe"; rmdir "$out"' EXIT
blood test
blood build --release -o "$out/probe"
wc -c "$out/probe"
ldd "$out/probe"
python3 check.py "$out/probe"
