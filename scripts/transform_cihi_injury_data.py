"""Reshape CIHI's published injury/trauma hospitalization table into a
tidy, analysis-ready extract, and validate the reshape against CIHI's own
published regional totals.

This implements, as runnable code, the transformation and validation
described in prose in case-study-phase-2-real-cihi-data.md:

  - re-encode the source file (published as Mac OS Roman, not UTF-8) to
    UTF-8 -- this is the RAW output: byte-for-byte the same structure CIHI
    published, title row, grand-total row, embedded footer and all;
  - identify and strip the title row (row 1), the grand-total row, and the
    embedded Notes/Sources footer block;
  - treat "x" cells as CIHI's small-cell suppression (statistical
    disclosure control), not as missing data: they become NULL with an
    explicit suppressed flag, never 0 and never silently dropped;
  - parse thousands-separated, quoted numbers ("1,097") explicitly, since
    the presence of "x" in a column otherwise causes a naive pandas read to
    infer object dtype and silently disable comma parsing;
  - reshape from one-row-per-cause/one-column-per-region into a long,
    tidy table: fiscal_year, cause_of_injury_group, region_code,
    region_name, hospitalizations, suppressed;
  - validate: sum hospitalizations by region (excluding suppressed cells)
    and check it against CIHI's own published Total row for that region.

IMPORTANT -- data, not code, is the restricted part here: CIHI's terms of
use (https://www.cihi.ca/en/about-cihi/terms-of-use) permit non-commercial
research/reference use of CIHI Materials, but do not permit redistributing
modified/derivative versions without CIHI's written authorization. This
script is original code and is freely shareable; the CIHI source file and
any tidy/RAW output derived from it are NOT included in this repository and
should not be committed to it. To actually run this against real data,
download the current "Injury and Trauma Emergency Department and
Hospitalization Statistics" release yourself from
https://www.cihi.ca/en/injury-and-trauma-emergency-department-and-hospitalization-statistics
and point --input at your local copy.

Usage:
    python3 transform_cihi_injury_data.py --input <path-to-cihi-csv> \
        --fiscal-year 2024-2025 --outdir <local-output-dir>

Requires: pandas.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

# CIHI abbreviates provinces/territories per Canada Post's mailing
# convention, not a formal StatCan or ISO 3166-2:CA code list (see the
# case study's glossary-term note on Region Code). Codes here are the plain
# two-letter postal abbreviations used in the fixture; extend/adjust this
# map to match whatever abbreviations the real source file actually uses.
REGION_NAMES = {
    "ON": "Ontario",
    "QC": "Quebec",
    "BC": "British Columbia",
    "AB": "Alberta",
    "MB": "Manitoba",
    "SK": "Saskatchewan",
    "NS": "Nova Scotia",
    "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador",
    "PE": "Prince Edward Island",
    "YT": "Yukon",
    "NT": "Northwest Territories",
    "NU": "Nunavut",
    "CAN": "Canada (total)",
}

# Order matters: these must match the column order in the source file
# (excluding the CAN national-total column, handled separately).
DEFAULT_REGION_CODES = [
    "ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL", "PE", "YT", "NT", "NU",
]

SOURCE_ENCODING = "mac_roman"
TOTAL_ROW_LABEL = "Total"
SUPPRESSION_MARKER = "x"


def reencode_to_utf8(input_path: Path, source_encoding: str = SOURCE_ENCODING) -> str:
    """Re-encode the raw file to UTF-8 only -- no structural changes.

    This is the RAW output described in the case study: faithful to what
    CIHI published, title row, grand-total row, embedded footer and all.
    """
    raw_bytes = input_path.read_bytes()
    return raw_bytes.decode(source_encoding)


def _parse_cell(value: str) -> tuple[float | None, bool]:
    """Parse one data cell: (numeric value or None, suppressed flag).

    Handles the "x" suppression marker and thousands-separated, quoted
    numbers (e.g. "1,097") explicitly, rather than relying on a naive
    pandas dtype-inference read (which silently stops comma-stripping once
    any cell in the column is non-numeric, per the case study's finding).
    """
    value = value.strip()
    if value == SUPPRESSION_MARKER:
        return None, True
    if value == "":
        return None, False
    return float(value.replace(",", "")), False


def reshape_to_tidy(utf8_text: str, fiscal_year: str, region_codes: list[str]) -> tuple[pd.DataFrame, dict]:
    """Parse the re-encoded source text into a tidy long-format table.

    Returns (tidy_df, published_region_totals), where published_region_totals
    is parsed from the source's own grand-total row, to be used for
    validation.
    """
    lines = utf8_text.splitlines()
    # Row 1 (index 0) is the title row, not a header -- the real header is
    # row 2 (index 1).
    header = lines[1].split(",")
    expected_cols = ["row_label", "cause_of_injury_group"] + region_codes + ["CAN", "row_total"]
    if header != expected_cols:
        raise ValueError(
            f"Unexpected header at line 2: {header!r}. "
            f"Expected: {expected_cols!r}. The source file's column layout "
            "may differ from what this script assumes -- check it by eye "
            "before trusting the reshape."
        )

    all_region_codes = region_codes + ["CAN"]
    records = []
    published_region_totals: dict[str, float] = {}
    seen_total_row = False

    for line in lines[2:]:
        fields = line.split(",")
        # csv-quoted thousands-separated numbers like "1,097" get split
        # across two fields by a naive line.split(","); rejoin them before
        # proceeding. (A real implementation should use the csv module for
        # full RFC-4180 correctness -- this keeps the demonstration simple
        # and explicit about exactly what it's correcting for.)
        fields = _rejoin_quoted_commas(fields)

        if len(fields) != len(expected_cols):
            continue  # blank/malformed footer line; not a data row

        row_label, cause = fields[0], fields[1]
        region_values = dict(zip(all_region_codes, fields[2:2 + len(all_region_codes)]))

        if cause == "" and row_label == "" and all(v == "" for v in region_values.values()):
            continue  # fully blank footer line

        if cause == TOTAL_ROW_LABEL:
            seen_total_row = True
            for code in all_region_codes:
                val, suppressed = _parse_cell(region_values[code])
                if suppressed:
                    raise ValueError(
                        f"Published Total row has a suppressed cell for "
                        f"region {code!r}; this script assumes totals are "
                        "never suppressed. Re-check the source before "
                        "proceeding."
                    )
                published_region_totals[code] = val if val is not None else 0.0
            continue

        if cause == "" or cause == "Notes" or seen_total_row:
            continue  # footer/notes row (appears after the total row)

        for code in all_region_codes:  # includes CAN: CIHI lists it as one of the 14 jurisdictions
            val, suppressed = _parse_cell(region_values[code])
            records.append({
                "fiscal_year": fiscal_year,
                "cause_of_injury_group": cause,
                "region_code": code,
                "region_name": REGION_NAMES.get(code, code),
                "hospitalizations": val,
                "suppressed": suppressed,
            })

    if not records:
        raise ValueError("No detail rows were parsed -- check the source file structure.")
    if not published_region_totals:
        raise ValueError(f"No row labeled {TOTAL_ROW_LABEL!r} was found to validate against.")

    return pd.DataFrame.from_records(records), published_region_totals


def _rejoin_quoted_commas(fields: list[str]) -> list[str]:
    """Rejoin fields that were split mid-value by a quoted thousands comma.

    e.g. ['...', '"1', '097"', '...'] -> ['...', '1097', '...']
    """
    out: list[str] = []
    i = 0
    while i < len(fields):
        f = fields[i]
        if f.startswith('"') and not f.endswith('"'):
            merged = f
            i += 1
            while i < len(fields) and not fields[i].endswith('"'):
                merged += "," + fields[i]
                i += 1
            if i < len(fields):
                merged += "," + fields[i]
            out.append(merged.strip('"').replace(",", ""))
        else:
            out.append(f.strip('"'))
        i += 1
    return out


def validate_against_published_totals(tidy: pd.DataFrame, published_region_totals: dict) -> dict:
    """Sum tidy hospitalizations by region (excluding suppressed cells) and
    compare against CIHI's own published Total row for that region.

    This does NOT validate the suppressed cells themselves -- there is no
    way to recover those from this file -- it only confirms the reshape
    didn't drop or duplicate anything it could otherwise account for.
    """
    computed = (
        tidy.loc[~tidy["suppressed"]]
        .groupby("region_code")["hospitalizations"]
        .sum()
        .to_dict()
    )
    results = {}
    for region, published_total in published_region_totals.items():
        computed_total = computed.get(region, 0.0)
        results[region] = {
            "published_total": published_total,
            "computed_total": computed_total,
            "matches": computed_total == published_total,
        }
    return results


def run(input_path: Path, fiscal_year: str, outdir: Path | None, region_codes: list[str]) -> int:
    utf8_text = reencode_to_utf8(input_path)
    tidy, published_totals = reshape_to_tidy(utf8_text, fiscal_year, region_codes)
    results = validate_against_published_totals(tidy, published_totals)

    n_regions = len(results)
    n_matched = sum(r["matches"] for r in results.values())
    print(f"Validated {n_matched}/{n_regions} regions against CIHI's published Total row:")
    for region, r in sorted(results.items()):
        status = "OK" if r["matches"] else "MISMATCH"
        print(f"  {region:>4}  published={r['published_total']:>10.0f}  "
              f"computed={r['computed_total']:>10.0f}  [{status}]")

    n_suppressed = int(tidy["suppressed"].sum())
    n_total = len(tidy)
    print(f"\n{n_suppressed}/{n_total} cells ({n_suppressed / n_total:.1%}) are suppressed "
          "(preserved as NULL + suppressed=True, not 0 and not dropped).")

    if outdir is not None:
        outdir.mkdir(parents=True, exist_ok=True)
        raw_out = outdir / (input_path.stem + "_RAW.csv")
        tidy_out = outdir / (input_path.stem + "_tidy.csv")
        raw_out.write_text(utf8_text, encoding="utf-8")
        tidy.to_csv(tidy_out, index=False)
        print(f"\nWrote {raw_out} and {tidy_out}")
        print("(Do not commit these to a public repo containing CIHI-derived "
              "data without CIHI's written authorization -- see the module "
              "docstring.)")

    return 0 if n_matched == n_regions else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path,
                         help="Path to your own local copy of the CIHI source CSV "
                              "(not included in this repo -- download it yourself).")
    parser.add_argument("--fiscal-year", required=True,
                         help='e.g. "2024-2025" -- added as a constant column since '
                              "the source table covers a single fiscal year.")
    parser.add_argument("--outdir", type=Path, default=None,
                         help="Optional local directory to write RAW/tidy CSVs to. "
                              "Omit to just print validation results.")
    parser.add_argument("--regions", default=",".join(DEFAULT_REGION_CODES),
                         help="Comma-separated province/territory codes, in the order "
                              "they appear as columns in the source file (excluding "
                              "the CAN national-total column).")
    args = parser.parse_args(argv)

    region_codes = args.regions.split(",")
    return run(args.input, args.fiscal_year, args.outdir, region_codes)


if __name__ == "__main__":
    sys.exit(main())
