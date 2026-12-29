"""Offline checks for the site, marketplace and installation instructions."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages"
SITE = "https://phenomenoner.github.io/context-canvas/"
REPO = "https://github.com/phenomenoner/context-canvas"


class SiteLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.links = []
        self.canonical = []
        self.scenes = []
        self.social = {}

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.ids.append(attributes["id"])
        if attributes.get("rel") == "canonical":
            self.canonical.append(attributes["href"])
        if "data-scene" in attributes:
            self.scenes.append(attributes["data-scene"])
        if "property" in attributes:
            self.social[attributes["property"]] = attributes.get("content")
        for key in ("src", "href"):
            if key in attributes:
                self.links.append(attributes[key])


class PublicSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (PAGES / "index.html").read_text(encoding="utf-8")
        cls.site = SiteLinks()
        cls.site.feed(cls.html)

    def test_one_public_entry_point(self):
        self.assertEqual(self.site.canonical, [SITE])
        self.assertEqual(self.site.social["og:url"], SITE)
        self.assertEqual(self.site.social["og:site_name"], "Context Canvas")
        sitemap = ElementTree.parse(PAGES / "sitemap.xml")
        self.assertEqual([entry.text for entry in sitemap.findall(".//{*}loc")], [SITE])
        self.assertEqual(len(self.site.ids), len(set(self.site.ids)))
        self.assertEqual(self.site.scenes, ["resume", "branch", "transfer"])
        for link in self.site.links:
            if link.startswith("#"):
                self.assertIn(link[1:], self.site.ids)
            elif link.startswith(REPO + "/blob/main/"):
                source = link.split("/blob/main/", 1)[1].split("#")[0]
                self.assertTrue((ROOT / source).is_file(), link)
            elif not link.startswith(("https://", "data:")):
                file = (PAGES / link).resolve()
                self.assertTrue(file.is_relative_to(PAGES.resolve()), link)
                self.assertTrue(file.exists(), link)

    def test_installation_examples_use_the_same_source_and_identity(self):
        commands = "\n".join([
            "codex plugin marketplace add phenomenoner/context-canvas --ref main",
            "codex plugin add context-canvas-codex@codex-app-plus",
            "codex plugin list",
        ])
        for text in [self.html] + [
            (ROOT / n).read_text(encoding="utf-8")
            for n in ["README.md", "README.en.md", "plugins/context-canvas-codex/README.md",
                      "docs/context-canvas-codex.md"]
        ]:
            self.assertIn(commands, text)

    def test_benchmark_links_to_the_version_actually_measured(self):
        record = json.loads((PAGES / "measurements.json").read_text(encoding="utf-8"))
        self.assertIn(f"Context Canvas {record['version']}", self.html)
        self.assertTrue(record["source"].startswith(
            f"{REPO}/blob/context-canvas-codex-v{record['version']}/"))
        self.assertIn("measurements.json", self.site.links)
        metadata = re.search(r'<script type="application/ld\+json">(.*?)</script>', self.html, re.S)
        self.assertIsNotNone(metadata)
        self.assertEqual(json.loads(metadata.group(1))["url"], SITE)


if __name__ == "__main__":
    unittest.main()
