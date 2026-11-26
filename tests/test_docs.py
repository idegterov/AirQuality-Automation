"""Validate relative Markdown links in the portable distribution."""
import re
import unittest
from pathlib import Path

class DocumentationLinks(unittest.TestCase):
    def test_relative_links(self):
        root = Path(__file__).resolve().parents[1]
        for doc in root.rglob("*.md"):
            for target in re.findall(r"\]\(([^) ]+)\)", doc.read_text()):
                if "://" in target or target.startswith("#"):
                    continue
                with self.subTest(doc=doc.name, link=target):
                    self.assertTrue((doc.parent / target.split("#")[0]).exists())
