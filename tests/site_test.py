"""Structure, links, samples and contrast of the built landing page.

Needs git with the release tag. Pass the site output directory as argv[1].
"""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SITE = Path(sys.argv.pop(1)).resolve()
TAG = "v0.1.0-alpha.2"
EVIDENCE_COMMIT = "38b5628"
ASSETS = ("site.css", "site.js", "favicon.svg")
TEXT_PAIRS = [(ink, ground)
              for ink in ("text", "quiet", "link", "accent")
              for ground in ("base", "raised", "sunken")]
OTHER_PAIRS = [("text", "selected"), ("text", "raised"), ("base", "accent"), ("ok", "base")]
CODE_PAIRS = [(ink, ground)
              for ink in ("code-key", "code-string", "code-literal", "accent", "quiet")
              for ground in ("base",)]


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.elements = []
        self.blocks = {}
        self.block = None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        self.elements.append((tag, values))
        if tag == "code" and "id" in values:
            self.block = values["id"]
            self.blocks[self.block] = ""

    def handle_endtag(self, tag):
        if tag == "code":
            self.block = None

    def handle_data(self, data):
        if self.block:
            self.blocks[self.block] += data

    def values(self, attribute, tags=None):
        return [values[attribute] for tag, values in self.elements
                if attribute in values and (tags is None or tag in tags)]


def tagged(path):
    return subprocess.run(["git", "show", f"{TAG}:{path}"], cwd=ROOT, check=True,
                          capture_output=True).stdout.decode("utf-8")


def luminance(color):
    channels = [int(color[start:start + 2], 16) / 255 for start in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


class LandingPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (SITE / "index.html").read_text(encoding="utf-8")
        cls.page = Page(cls.source)

    def test_has_one_heading_and_unique_anchor_targets(self):
        ids = self.page.values("id")
        self.assertEqual(1, sum(tag == "h1" for tag, _ in self.page.elements))
        self.assertEqual(sorted(set(ids)), sorted(ids))
        for link in self.page.values("href"):
            if link.startswith("#"):
                self.assertIn(link[1:], ids)
        for name in ("aria-labelledby", "aria-controls", "data-copy"):
            for target in self.page.values(name):
                self.assertIn(target, ids, name)

    def test_loads_only_relative_assets_that_exist(self):
        loaded = self.page.values("src") + self.page.values("href", tags=("link",))
        self.assertEqual(sorted(ASSETS), sorted(loaded))
        for name in loaded:
            self.assertTrue((SITE / name).is_file(), name)
        styles = (SITE / "site.css").read_text(encoding="utf-8")
        self.assertNotRegex(styles, r"@import|url\(")

    def test_links_to_the_tagged_release(self):
        links = [link for link in self.page.values("href", tags=("a",)) if "://" in link]
        self.assertIn(f"https://github.com/VickCG/blood-etl/releases/tag/{TAG}", links)
        for link in links:
            self.assertTrue(link.startswith("https://"), link)
            self.assertNotRegex(link, r"/releases/latest|/blob/(main|dev)/")
            if "/blob/" in link:
                self.assertRegex(link, rf"/blob/({TAG}|{EVIDENCE_COMMIT})/")

    def test_quotes_the_published_benchmark_figures(self):
        report = subprocess.run(
            ["git", "show", f"{EVIDENCE_COMMIT}:experiments/baseline/base-1000-warm.json"],
            cwd=ROOT, check=True, capture_output=True).stdout
        for row in json.loads(report)["summary"]:
            self.assertEqual(row["runs"], row["verified"])
            self.assertIn(f">{row['median_seconds']:.2f} s<", self.source)

    def test_shows_the_tagged_sample_exactly(self):
        self.assertEqual(tagged("examples/typed-stores/stores.csv"),
                         self.page.blocks["sample-input"])
        self.assertEqual(tagged("examples/typed-stores/plan.yaml"), self.page.blocks["code-plan"])
        self.assertEqual('{"store":"ABC","price":1.25,"active":true}\n',
                         self.page.blocks["sample-output"])
        self.assertIn(f"version={TAG}\n", self.page.blocks["code-install"])
        self.assertEqual(self.page.blocks["code-run"], self.page.blocks["code-first-run"])
        for command in self.page.blocks["code-first-run"].splitlines():
            self.assertIn(command, tagged("README.md").splitlines())

    def test_describes_itself(self):
        metas = {values.get("name") or values.get("property"): values.get("content")
                 for tag, values in self.page.elements if tag == "meta"}
        for name in ("viewport", "color-scheme", "description", "og:title", "og:description"):
            self.assertTrue(metas.get(name), name)
        self.assertIn('<html lang="en">', self.source)
        self.assertIn('<meta charset="utf-8">', self.source)
        self.assertRegex(self.source, r"<title>[^<]+</title>")

    def test_links_to_performance_only_when_it_is_shown(self):
        is_shown = "performance" in self.page.values("id")
        self.assertEqual(is_shown, "#performance" in self.page.values("href"))

    def test_both_themes_keep_text_readable(self):
        themes = re.findall(r":root\{([^}]*)\}", self.source)
        scoped = re.findall(r"\.dark\{([^}]*)\}", self.source)
        self.assertEqual((2, 1), (len(themes), len(scoped)))
        for declarations in themes + scoped:
            colors = dict(re.findall(r"--([\w-]+):#([0-9a-f]{6});", declarations))
            pairs = TEXT_PAIRS + OTHER_PAIRS + (CODE_PAIRS if declarations in scoped else [])
            for ink, ground in pairs:
                with self.subTest(theme=colors["base"], ink=ink, ground=ground):
                    self.assertGreaterEqual(contrast(colors[ink], colors[ground]), 4.5)


if __name__ == "__main__":
    unittest.main()
