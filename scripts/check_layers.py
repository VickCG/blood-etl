"""Check the layers under src and keep them apart from the site package."""
from pathlib import Path
import re
import sys

from check_style import BLOCK_STRING, STRING, blank_block

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "core": set(),
    "formats": {"core"},
    "transforms": {"core", "formats"},
    "config": {"core", "transforms"},
    "storage": {"core"},
    "runner": {"core", "formats", "transforms", "storage"},
    "connectors": {"core", "storage"},
    "cli": {"core", "formats", "transforms", "config", "storage", "runner", "connectors"},
}
PURE = {"core", "transforms"}
PACKAGES = {"src": ("etl", "site"), "site": ("site", "etl")}
DEFINITION = re.compile(r"^(?:pub |priv )?(fn|struct|enum|const)\s+(\w+)", re.MULTILINE)


def layer_of(path):
    parts = Path(path).parts
    return parts[1] if len(parts) == 3 and parts[1] in ALLOWED else None


def strip(source):
    masked = BLOCK_STRING.sub(blank_block, source)
    return "\n".join(STRING.sub('""', line).split("//")[0] for line in masked.splitlines())


def definitions(sources):
    owners = {}
    for path, source in sources.items():
        for kind, name in DEFINITION.findall(strip(source)):
            owners[name] = (layer_of(path), kind)
    return owners


def uses(code, name, kind):
    suffix = r"\s*[(<]" if kind == "fn" else r"\b(?!\s*:(?!:))"
    return re.search(rf"(?<![.\w]){name}{suffix}", code)


def check_file(path, source, owners):
    layer = layer_of(path)
    if layer is None:
        yield f"{path}: put the file in src/<layer>/, one of: {', '.join(ALLOWED)}"
        return
    code = strip(source)
    if not code.startswith("namespace etl"):
        yield f"{path}: declare namespace etl on the first line"
    if layer in PURE and re.search(r"\bneeds\s*\{", code):
        yield f"{path}: {layer} is pure and cannot declare effects with needs"
    for name, (owner, kind) in sorted(owners.items()):
        if owner and owner != layer and owner not in ALLOWED[layer] and uses(code, name, kind):
            yield f"{path}: {layer} cannot use {name} from {owner}"


def check_boundary(sources):
    for path, source in sorted(sources.items()):
        own, other = PACKAGES[Path(path).parts[0]]
        code = strip(source)
        if not code.startswith(f"namespace {own}"):
            yield f"{path}: declare namespace {own} on the first line"
        if re.search(rf"(?<![.\w]){other}\.\w", code):
            yield f"{path}: the {own} and {other} packages cannot use each other"


def check_manifests(manifests):
    for path, manifest in sorted(manifests.items()):
        other = "etl" if Path(path).parts[0] == "site" else "site"
        if re.search(rf'name:\s*"{other}"|path:\s*"[^"]*\b{other}\b', manifest):
            yield f"{path}: the manifest cannot depend on the {other} package"


def read(paths):
    return {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8") for path in paths}


def check(sources):
    owners = definitions(sources)
    for path, source in sorted(sources.items()):
        yield from check_file(path, source, owners)


if __name__ == "__main__":
    sources = read((ROOT / "src").rglob("*.blood"))
    site_sources = read((ROOT / "site" / "src").rglob("*.blood"))
    manifests = read([ROOT / "package.blood", ROOT / "site" / "package.blood"])
    errors = [*check(sources), *check_boundary({**sources, **site_sources}),
              *check_manifests(manifests)]
    if errors:
        sys.exit("\n".join(errors))
    print("Source layer checks passed.")
