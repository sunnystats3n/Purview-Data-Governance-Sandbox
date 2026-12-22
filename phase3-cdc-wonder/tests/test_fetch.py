"""Offline unit tests for fetch_national_injury_mortality.py.

These run against a saved, genuine (trimmed) CDC WONDER response fixture
-- no network call, no rate limit, no dependency on CDC's service being
up. The live end-to-end path (actually calling CDC WONDER) is exercised
separately by running the script itself, not by this suite.
"""

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fetch_national_injury_mortality import (  # noqa: E402
    KNOWN_TOTAL_FIREARM_DEATHS_2020,
    add_param,
    parse_results,
    set_param,
    validate_against_known_total,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_response_2020.xml"


class TestParseResults(unittest.TestCase):
    def setUp(self):
        self.xml_text = FIXTURE.read_text(encoding="utf-8")
        self.records = parse_results(self.xml_text, "2020")

    def test_row_count(self):
        # 4 Unintentional rows + 1 each for Suicide/Homicide/Undetermined/
        # Legal Intervention (Firearm) = 8, matching the trimmed fixture.
        self.assertEqual(len(self.records), 8)

    def test_fields_parsed_correctly(self):
        fall = next(r for r in self.records if r["injury_mechanism"] == "Fall")
        self.assertEqual(fall["injury_intent"], "Unintentional")
        self.assertEqual(fall["deaths"], 42114)
        self.assertEqual(fall["population"], 329484123)
        self.assertFalse(fall["suppressed"])

    def test_thousands_separators_stripped(self):
        suicide_firearm = next(
            r for r in self.records
            if r["injury_intent"] == "Suicide" and r["injury_mechanism"] == "Firearm"
        )
        self.assertEqual(suicide_firearm["deaths"], 24292)

    def test_reconciles_against_published_total(self):
        self.assertTrue(validate_against_known_total(self.records))

    def test_reconciliation_fails_on_corrupted_data(self):
        corrupted = [dict(r) for r in self.records]
        for r in corrupted:
            if r["injury_mechanism"] == "Firearm" and r["injury_intent"] == "Suicide":
                r["deaths"] = r["deaths"] - 1  # introduce a deliberate error
        self.assertFalse(validate_against_known_total(corrupted))

    def test_known_total_matches_fixture_constant(self):
        # Guards against silently changing one without the other.
        self.assertEqual(KNOWN_TOTAL_FIREARM_DEATHS_2020, 45222)


class TestNoDataTableRaises(unittest.TestCase):
    def test_raises_with_messages_on_error_response(self):
        error_xml = (
            "<page><title>Processing Error</title>"
            "<message>Only national data are available for this dataset "
            "when using the WONDER web service.</message></page>"
        )
        with self.assertRaises(RuntimeError) as ctx:
            parse_results(error_xml, "2020")
        self.assertIn("Only national data", str(ctx.exception))


class TestTemplateParamHelpers(unittest.TestCase):
    def setUp(self):
        self.root = ET.Element("request-parameters")
        p = ET.SubElement(self.root, "parameter")
        ET.SubElement(p, "name").text = "B_1"
        ET.SubElement(p, "value").text = "*None*"

    def test_set_param_updates_existing(self):
        set_param(self.root, "B_1", "D76.V22")
        self.assertEqual(self.root.find("parameter/value").text, "D76.V22")

    def test_set_param_raises_if_missing(self):
        with self.assertRaises(KeyError):
            set_param(self.root, "does_not_exist", "x")

    def test_add_param_creates_new(self):
        add_param(self.root, "O_show_suppressed", "true")
        names = [p.findtext("name") for p in self.root.findall("parameter")]
        self.assertIn("O_show_suppressed", names)

    def test_add_param_updates_if_already_present(self):
        add_param(self.root, "B_1", "D76.V9-level1")  # already exists
        values = [p.findtext("value") for p in self.root.findall("parameter")
                   if p.findtext("name") == "B_1"]
        self.assertEqual(values, ["D76.V9-level1"])  # updated in place, not duplicated


if __name__ == "__main__":
    unittest.main()
