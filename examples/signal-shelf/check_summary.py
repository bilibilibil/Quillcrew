"""Acceptance command for the summary exercise, run from the project root."""
from pathlib import Path
import unittest
from unittest.mock import patch
from backend import api


class Summary(unittest.TestCase):
    def test_counts_follow_the_dataset(self):
        for values in ([], ["active", "paused", "active"]):
            with self.subTest(values=values), patch.object(api, "PROJECTS", [
                    {"name": str(n), "status": status} for n, status in enumerate(values)]):
                self.assertEqual(api.projects("summary"), (200, {
                    "total": len(values), "active": values.count("active"), "paused": values.count("paused")}))

    def test_page_has_summary(self):
        from html.parser import HTMLParser

        class Elements(HTMLParser):
            ids = set()

            def handle_starttag(self, tag, attrs):
                self.ids.add(dict(attrs).get("id"))

        parser = Elements()
        parser.feed(Path("frontend/index.html").read_text())
        self.assertIn("summary", parser.ids)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover("tests")
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(Summary))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
