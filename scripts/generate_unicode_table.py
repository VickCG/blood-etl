"""Write the Unicode tables of src/transforms from the Unicode data of this Python."""
from pathlib import Path
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "src" / "transforms" / "unicode_table.blood"
LETTER_TARGET = ROOT / "src" / "transforms" / "letter_table.blood"
LATIN_BLOCKS = (range(0x00C0, 0x0250), range(0x1E00, 0x1F00))
MARKS = range(0x0300, 0x0370)
SINGLETON_MARKS = (0x0340, 0x0341, 0x0343, 0x0344)
PAIRS_PER_LINE = 4
CLASSES_PER_LINE = 6
SINGLES_PER_LINE = 4
RANGES_PER_LINE = 4
CODE_SPACE = 0x110000


def escape(code):
    return "\\u{%x}" % code


def decomposition(code):
    mapped = unicodedata.decomposition(chr(code))
    if not mapped or mapped.startswith("<"):
        return []
    return [int(part, 16) for part in mapped.split()]


def pairs():
    codes = [code for block in LATIN_BLOCKS for code in block]
    found = [(code, decomposition(code)) for code in codes]
    return [(code, parts) for code, parts in found if len(parts) == 2]


def table(name, entries, size):
    lines = ["".join(entries[at:at + size]) for at in range(0, len(entries), size)]
    body = "\n".join("    " + line for line in lines)
    return f'const {name}: str = """\n{body}\n    """'


def is_name_code(code):
    return unicodedata.category(chr(code))[0] in "LN"


def name_ranges():
    starts = [code for code in range(CODE_SPACE)
              if is_name_code(code) and (code == 0 or not is_name_code(code - 1))]
    ends = [code for code in range(CODE_SPACE)
            if is_name_code(code) and (code + 1 == CODE_SPACE or not is_name_code(code + 1))]
    return [escape(start) + escape(end) for start, end in zip(starts, ends)]


def write_letter_table():
    ranges = name_ranges()
    body = ["namespace etl", table("LETTER_AND_NUMBER_RANGES", ranges, RANGES_PER_LINE)]
    LETTER_TARGET.write_text("\n\n".join(body) + "\n", encoding="utf-8")
    print(f"{len(ranges)} letter and number ranges")


def main():
    composites = [escape(code) + "".join(map(escape, parts)) for code, parts in pairs()]
    classes = [
        escape(code) + escape(unicodedata.combining(chr(code)))
        for code in MARKS if unicodedata.combining(chr(code))
    ]
    singles = [
        escape(code) + "".join(map(escape, decomposition(code)))
        for code in SINGLETON_MARKS if len(decomposition(code)) == 1
    ]
    body = [
        "namespace etl",
        f'const UNICODE_TABLE_VERSION: str = "{unicodedata.unidata_version}"',
        table("LATIN_COMPOSITIONS", composites, PAIRS_PER_LINE),
        table("MARK_CLASSES", classes, CLASSES_PER_LINE),
        table("MARK_ALIASES", singles, SINGLES_PER_LINE),
    ]
    TARGET.write_text("\n\n".join(body) + "\n", encoding="utf-8")
    print(f"{len(composites)} compositions, {len(classes)} mark classes, {len(singles)} aliases")
    write_letter_table()


if __name__ == "__main__":
    main()
