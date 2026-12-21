"""The page text stays in content/site.json, and private details stay out."""

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content" / "site.json"

FORBIDDEN_KEYS = {
    "email",
    "e-mail",
    "phone",
    "telephone",
    "mobile",
    "clearance",
    "address",
    "street",
    "employer",
    "ssn",
}


def walk_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from walk_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_keys(item)


def walk_strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from walk_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_strings(item)
    elif isinstance(value, str):
        yield value


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(CONTENT.read_text(encoding="utf-8"))

    def test_required_sections(self):
        for key in ("name", "role", "location", "bio", "links", "skills", "certifications", "education", "projects"):
            self.assertIn(key, self.data)
        self.assertEqual(self.data["name"], "Garrett Keeler")
        self.assertIn("San Ramon", self.data["location"])

    def test_placeholders_are_marked_todo(self):
        self.assertTrue(self.data["bio"].startswith("TODO"))
        self.assertGreaterEqual(len(self.data["projects"]), 2)
        for project in self.data["projects"]:
            self.assertTrue(project["description"].startswith("TODO"), project["name"])
        self.assertEqual(self.data["projects"][0]["name"], "This website")
        self.assertIn("github.com/garrett-keeler/portfolio", self.data["projects"][0]["url"])

    def test_github_link_and_known_credentials(self):
        urls = [link["url"] for link in self.data["links"]]
        self.assertIn("https://github.com/garrett-keeler", urls)
        names = [item["name"] for item in self.data["certifications"]]
        self.assertTrue(any("Google IT Support" in name for name in names))
        self.assertTrue(any("CLF-C02" in name for name in names))
        self.assertTrue(any("Linux Essentials" in name for name in names))
        self.assertEqual(self.data["education"]["school"], "Western Governors University")
        self.assertIn("Network and Security Foundations", self.data["education"]["completed"])
        self.assertIn("Technical Communication", self.data["education"]["completed"])
        self.assertIn("Linux Foundations", self.data["education"]["studying"])

    def test_no_contact_details_or_clearance(self):
        for key in walk_keys(self.data):
            self.assertNotIn(key.lower(), FORBIDDEN_KEYS)
        for text in walk_strings(self.data):
            self.assertNotIn("@", text)
