"""Automated tests for transform_cihi_injury_data.py, run against the
synthetic fixture (tests/fixtures/synthetic_injury_sample.csv) -- never
against real CIHI data (see the script's module docstring for why).

Run with:
    python3 -m unittest tests.test_transform -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from transform_cihi_injury_data import (  # noqa: E402
    DEFAULT_REGION_CODES,
    reencode_to_utf8,
    reshape_to_tidy,
    validate_against_published_totals,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "synthetic_injury_sample.csv"

EXPECTED_REGION_TOTALS = {
    "ON": 1717, "QC": 895, "BC": 700, "AB": 350, "MB": 120, "SK": 80,
    "NS": 40, "NB": 14, "NL": 24, "PE": 15, "YT": 4, "NT": 2, "NU": 4,
    "CAN": 3965,
}


class TestReencode(unittest.TestCase):
    def test_source_fixture_is_not_valid_utf8(self):
        # Confirms the fixture actually exercises the encoding-handling
        # path, rather than happening to already be UTF-8.
        with self.assertRaises(UnicodeDecodeError):
            FIXTURE.read_bytes().decode("utf-8")

    def test_reencode_produces_valid_utf8_with_structure_intact(self):
        text = reencode_to_utf8(FIXTURE)
        text.encode("utf-8")  # raises if not representable; it will be
        self.assertIn("Injury/Trauma Emergency Department Hospitalizations", text)
        self.assertIn("— Synthetic Test Fixture", text)  # en dash preserved
        self.assertEqual(text.splitlines()[1].split(",")[0], "row_label")


class TestReshapeAndValidate(unittest.TestCase):
    def setUp(self):
        text = reencode_to_utf8(FIXTURE)
        self.tidy, self.published_totals = reshape_to_tidy(
            text, fiscal_year="2024-2025", region_codes=DEFAULT_REGION_CODES
        )

    def test_published_totals_match_expected(self):
        self.assertEqual(self.published_totals, EXPECTED_REGION_TOTALS)

    def test_tidy_has_expected_columns(self):
        self.assertEqual(
            list(self.tidy.columns),
            ["fiscal_year", "cause_of_injury_group", "region_code",
             "region_name", "hospitalizations", "suppressed"],
        )

    def test_tidy_row_count(self):
        # 4 cause-of-injury groups x 14 jurisdictions (13 provinces/
        # territories + CAN) = 56 detail rows; no title/header/total/footer
        # rows leaked into the tidy output.
        self.assertEqual(len(self.tidy), 56)

    def test_suppressed_cells_are_null_not_zero_and_not_dropped(self):
        suppressed = self.tidy[self.tidy["suppressed"]]
        self.assertEqual(len(suppressed), 8)
        self.assertTrue(suppressed["hospitalizations"].isna().all())

    def test_no_footer_or_total_row_leaked_into_tidy(self):
        causes = set(self.tidy["cause_of_injury_group"])
        self.assertNotIn("Total", causes)
        self.assertNotIn("Notes", causes)
        self.assertEqual(
            causes,
            {"Falls", "Transport collisions", "Accidental poisoning", "Assault"},
        )

    def test_validation_passes_for_all_14_jurisdictions(self):
        results = validate_against_published_totals(self.tidy, self.published_totals)
        self.assertEqual(len(results), 14)
        mismatches = {r: v for r, v in results.items() if not v["matches"]}
        self.assertEqual(mismatches, {}, f"Regions failing reconciliation: {mismatches}")

    def test_thousands_separator_parsed_correctly(self):
        row = self.tidy[
            (self.tidy["cause_of_injury_group"] == "Accidental poisoning")
            & (self.tidy["region_code"] == "ON")
        ]
        self.assertEqual(row["hospitalizations"].iloc[0], 1097.0)


class TestGuardRails(unittest.TestCase):
    """The unhappy paths: a source file that doesn't match this script's
    assumptions should fail loudly, not silently produce wrong numbers."""

    def test_unexpected_header_raises(self):
        text = reencode_to_utf8(FIXTURE)
        lines = text.splitlines()
        lines[1] = lines[1].replace("row_label", "unexpected_column_name")
        corrupted = "\n".join(lines)
        with self.assertRaises(ValueError):
            reshape_to_tidy(corrupted, "2024-2025", DEFAULT_REGION_CODES)

    def test_suppressed_total_row_cell_raises(self):
        text = reencode_to_utf8(FIXTURE)
        lines = text.splitlines()
        total_idx = next(i for i, l in enumerate(lines) if l.split(",")[1] == "Total")
        fields = lines[total_idx].split(",")
        fields[2] = "x"  # suppress the ON cell in the Total row
        lines[total_idx] = ",".join(fields)
        corrupted = "\n".join(lines)
        with self.assertRaises(ValueError):
            reshape_to_tidy(corrupted, "2024-2025", DEFAULT_REGION_CODES)


if __name__ == "__main__":
    unittest.main()
