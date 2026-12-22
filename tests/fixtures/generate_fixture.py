"""Generates the synthetic test fixture for transform_cihi_injury_data.py.

This is fabricated data shaped to match the *structural* description in
case-study-phase-2-real-cihi-data.md (title row, header on row 2, a
footer/notes block, small-cell suppression marked "x", thousands-separated
quoted numbers, Mac OS Roman encoding with em/en dashes). It contains no real
CIHI figures -- it exists only so the transform script's logic can be run
and checked without redistributing CIHI's own published Materials.

Run once to (re)generate synthetic_injury_sample.csv:
    python3 tests/fixtures/generate_fixture.py
"""

import csv
import io

REGIONS = [
    "ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL", "PE", "YT", "NT", "NU",
]

# Each row: label, {region: value-or-None-if-suppressed}
ROWS = [
    ("Falls", {
        "ON": 120, "QC": 95, "BC": 80, "AB": 40, "MB": 15, "SK": 10,
        "NS": 8, "NB": 5, "NL": None, "PE": 3, "YT": None, "NT": None, "NU": 2,
    }),
    ("Transport collisions", {
        "ON": 200, "QC": 150, "BC": 130, "AB": 70, "MB": 25, "SK": 18,
        "NS": 12, "NB": 9, "NL": 6, "PE": 4, "YT": 1, "NT": None, "NU": None,
    }),
    ("Accidental poisoning", {
        "ON": 1097, "QC": 430, "BC": 310, "AB": 150, "MB": 45, "SK": 30,
        "NS": 20, "NB": None, "NL": 10, "PE": 5, "YT": 2, "NT": 1, "NU": 1,
    }),
    ("Assault", {
        "ON": 300, "QC": 220, "BC": 180, "AB": 90, "MB": 35, "SK": 22,
        "NS": None, "NB": None, "NL": 8, "PE": 3, "YT": 1, "NT": 1, "NU": 1,
    }),
]


def fmt(value):
    if value is None:
        return "x"
    if value > 999:
        # Comma-separated thousands; csv.writer will add the surrounding
        # quotes itself since the value contains the delimiter character --
        # don't add them manually here, or they get double-escaped.
        return f"{value:,}"
    return str(value)


def main():
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")

    # Row 1: title row (not a header). A real comma + an en dash, to
    # exercise both CSV-quoting and non-UTF-8 encoding handling.
    title_row = [""] * 17
    title_row[1] = "Injury/Trauma Emergency Department Hospitalizations — Synthetic Test Fixture, 2024–2025"
    w.writerow(title_row)

    # Row 2: the real header.
    header = ["row_label", "cause_of_injury_group"] + REGIONS + ["CAN", "row_total"]
    w.writerow(header)

    # Rows 3-6: the four synthetic cause-of-injury detail rows.
    region_totals = {r: 0 for r in REGIONS}
    for label, values in ROWS:
        row = ["", label]
        can_total = 0
        for r in REGIONS:
            v = values[r]
            row.append(fmt(v))
            if v is not None:
                can_total += v
                region_totals[r] += v
        row.append(str(can_total))  # CAN = sum of displayed (non-suppressed) cells
        row.append("")  # row_total: unused trailing column
        w.writerow(row)

    # Row 7: grand-total row, same shape as the detail rows above it.
    total_row = ["", "Total"] + [str(region_totals[r]) for r in REGIONS]
    total_row.append(str(sum(region_totals.values())))  # CAN total
    total_row.append("")
    w.writerow(total_row)

    # Rows 8-13: embedded Notes/Sources footer block, same 17-field shape,
    # mostly empty.
    blank = [""] * 17
    w.writerow(blank)
    note1 = [""] * 17
    note1[1] = "Notes"
    w.writerow(note1)
    note2 = [""] * 17
    note2[1] = "x: cell suppressed due to small cell size (disclosure control)."
    w.writerow(note2)
    note3 = [""] * 17
    note3[1] = "Source: Synthetic test fixture — not real CIHI data."
    w.writerow(note3)
    w.writerow(blank)
    w.writerow(blank)

    text = buf.getvalue()
    with open("tests/fixtures/synthetic_injury_sample.csv", "wb") as f:
        f.write(text.encode("mac_roman"))

    print("Wrote tests/fixtures/synthetic_injury_sample.csv (Mac OS Roman encoded)")
    print("Region totals (for manual cross-check):", region_totals)


if __name__ == "__main__":
    main()
