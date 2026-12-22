"""Fetch national unintentional-injury mortality counts by mechanism from
CDC WONDER's Underlying Cause of Death database (D76), via their documented
request_xml API -- not by scraping the interactive web form.

This data is U.S. federal government work and is in the public domain
(no copyright, unlike CIHI's materials): the real fetched output can be
committed directly to this repository, no synthetic-fixture workaround
needed.

Two non-obvious platform behaviors were found by hands-on testing and are
encoded here rather than just asserted:

1. CDC WONDER's automated web-service API refuses any query that groups
   or filters by sub-national geography (state/county/region) --
   "Only national data are available for this dataset when using the
   WONDER web service." This is a deliberate privacy safeguard (against
   bulk-scraping small-geography mortality data), confirmed by reproducing
   the exact same "Processing Error" regardless of which other query
   parameters were changed. The interactive web UI does allow sub-national
   breakdowns; the automated API does not.

2. A "V_" value parameter (e.g. V_D76.V22, Injury Intent) that has no
   corresponding "F_" filter parameter does NOT actually restrict results
   when set to a specific value on its own -- it must be promoted to a
   "B_" group-by dimension to take effect at all. Verified concretely:
   setting V_D76.V22="1" (Unintentional) alone returned 45,222 firearm
   deaths for 2020 -- the well-known *all-intents-combined* total, not an
   unintentional-only count (real unintentional firearm deaths run in the
   hundreds per year). Only after adding Injury Intent as B_1 did the
   "Unintentional" row correctly show 535 firearm deaths. This matches how
   CDC's own official example query (Example2, fetched from
   https://wonder.cdc.gov/wonder/help/api-examples/D76_Example2-req.xml)
   was already structured -- it groups by Intent and Mechanism together,
   which in hindsight was the intended pattern, not an arbitrary choice.

A third mistake caught in the same way: the official example template was
originally built for an infant-mortality demonstration, with the "Single-
Year Ages" control active and set to value "0" -- which is NOT a sentinel
for "All Ages" (that sentinel is "*All*"), it is literally "< 1 year".
Left unchanged, every count in this script would have been infants only.
Fixed by explicitly switching to the "Ten-Year Age Groups" control with
its real "All Ages" value.

Usage:
    python3 fetch_national_injury_mortality.py --year 2020 --outdir .
"""

from __future__ import annotations

import argparse
import ssl
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode

import certifi

# Use certifi's CA bundle explicitly rather than the platform default --
# on some systems (notably older macOS Python.org installs) the stdlib ssl
# module can't locate a usable local CA store, which breaks urlopen with a
# CERTIFICATE_VERIFY_FAILED error even though curl and browsers work fine
# against the same host.
_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())

TEMPLATE_URL = "https://wonder.cdc.gov/wonder/help/api-examples/D76_Example2-req.xml"
ENDPOINT = "https://wonder.cdc.gov/controller/datarequest/D76"


def load_template(path: Path | None) -> ET.ElementTree:
    if path is not None and path.exists():
        return ET.parse(path)
    req = Request(TEMPLATE_URL, headers={"User-Agent": "clinSurvTools-portfolio/1.0"})
    with urlopen(req, timeout=30, context=_SSL_CONTEXT) as resp:
        data = resp.read()
    root = ET.fromstring(data)
    return ET.ElementTree(root)


def set_param(root: ET.Element, name: str, value: str) -> None:
    for p in root.findall("parameter"):
        if p.findtext("name") == name:
            p.find("value").text = value
            return
    raise KeyError(f"parameter not found in template: {name}")


def add_param(root: ET.Element, name: str, value: str) -> None:
    """Add a parameter the template doesn't already have (e.g. the
    show-suppressed/show-zeros toggles, which Example2 simply omits --
    omitting them is equivalent to leaving the web form's corresponding
    checkboxes unchecked, which hides suppressed and zero-count rows
    rather than showing them explicitly)."""
    for p in root.findall("parameter"):
        if p.findtext("name") == name:
            p.find("value").text = value
            return
    param = ET.SubElement(root, "parameter")
    ET.SubElement(param, "name").text = name
    ET.SubElement(param, "value").text = value


def build_request_xml(template: ET.ElementTree, year: str) -> str:
    root = template.getroot()

    set_param(root, "B_1", "D76.V22")   # Group by Injury Intent
    set_param(root, "B_2", "D76.V23")   # And by Injury Mechanism (required -- see module docstring, point 2)
    set_param(root, "F_D76.V1", year)
    set_param(root, "I_D76.V1", f"{year} ({year})\n")
    set_param(root, "O_age", "D76.V5")      # Ten-Year Age Groups control active
    set_param(root, "V_D76.V5", "*All*")    # the REAL "All Ages" sentinel -- see module docstring, point 3
    set_param(root, "O_title", f"NationalInjuryMortality_IntentByMechanism_{year}")
    set_param(root, "dataset_label", "Underlying Cause of Death, 1999-2020")
    set_param(root, "dataset_vintage", "2020")
    # Show suppressed and zero-count rows explicitly rather than silently
    # hiding them (CDC WONDER's own default) -- same principle applied to
    # CIHI's suppression markers in Phase 2: preserve the fact of
    # suppression, never drop it silently.
    add_param(root, "O_show_suppressed", "true")
    add_param(root, "O_show_zeros", "true")

    return ET.tostring(root, encoding="unicode")


def fetch(request_xml: str) -> str:
    body = urlencode({
        "request_xml": request_xml,
        "accept_datause_restrictions": "true",
    }).encode()
    req = Request(ENDPOINT, data=body, method="POST",
                   headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urlopen(req, timeout=60, context=_SSL_CONTEXT) as resp:
        return resp.read().decode("utf-8")


def parse_results(xml_text: str, year: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    data_table = root.find(".//data-table")
    if data_table is None:
        messages = [m.text for m in root.findall(".//message")]
        raise RuntimeError(f"No data-table in response; messages: {messages}")

    records = []
    for row in data_table.findall("r"):
        cells = row.findall("c")
        values = [c.get("l") or c.get("v") for c in cells]
        # Each row is: intent, mechanism, deaths, population, crude rate (5 cells).
        if len(values) != 5:
            continue
        intent, mechanism, deaths, population, _crude_rate = values
        if deaths in (None, "Missing", "Suppressed"):
            deaths_val = None
            suppressed = True
        else:
            deaths_val = int(deaths.replace(",", ""))
            suppressed = False
        records.append({
            "year": year,
            "injury_intent": intent,
            "injury_mechanism": mechanism,
            "deaths": deaths_val,
            "suppressed": suppressed,
            "population": int(population.replace(",", "")),
        })
    return records


# Independent, citable external benchmark: total firearm deaths across ALL
# intents, 2020, per CDC/NVSS data as reported in Johns Hopkins Bloomberg
# School of Public Health, "A Year in Review: 2020 Gun Deaths in the U.S."
# (https://publichealth.jhu.edu/sites/default/files/2022-05/2020-gun-deaths-in-the-us-4-28-2022-b.pdf),
# cited as "the highest number ever recorded by the CDC" at the time. This
# is the same reconciliation idea as the CIHI Phase 2 Total-row check, but
# against a published external figure rather than a same-query total row
# (this query has no such row, since geography/total breakdowns aren't
# available via the API -- see module docstring, point 1).
KNOWN_TOTAL_FIREARM_DEATHS_2020 = 45222


def validate_against_known_total(records: list[dict]) -> bool:
    total = sum(r["deaths"] for r in records
                if r["injury_mechanism"] == "Firearm" and r["deaths"] is not None)
    matches = total == KNOWN_TOTAL_FIREARM_DEATHS_2020
    status = "OK" if matches else "MISMATCH"
    print(f"Validation: summed Firearm deaths across all intents = {total:,} "
          f"(published total: {KNOWN_TOTAL_FIREARM_DEATHS_2020:,}) [{status}]")
    return matches


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", default="2020")
    parser.add_argument("--template", type=Path, default=None,
                         help="Local copy of the example XML template (skips re-downloading it).")
    parser.add_argument("--outdir", type=Path, default=Path("."))
    args = parser.parse_args(argv)

    template = load_template(args.template)
    request_xml = build_request_xml(template, args.year)
    response_xml = fetch(request_xml)
    records = parse_results(response_xml, args.year)

    args.outdir.mkdir(parents=True, exist_ok=True)
    raw_path = args.outdir / f"raw_response_{args.year}.xml"
    raw_path.write_text(response_xml, encoding="utf-8")
    out_csv = args.outdir / f"national_injury_mortality_{args.year}.csv"
    with out_csv.open("w") as f:
        f.write("year,injury_intent,injury_mechanism,deaths,suppressed,population\n")
        for r in records:
            deaths_str = "" if r["deaths"] is None else str(r["deaths"])
            f.write(f'{r["year"]},{r["injury_intent"]},"{r["injury_mechanism"]}",'
                    f'{deaths_str},{r["suppressed"]},{r["population"]}\n')

    print(f"Wrote {len(records)} rows to {out_csv}")
    unintentional = [r for r in records if r["injury_intent"] == "Unintentional"]
    print(f"{len(unintentional)} Unintentional-intent rows, e.g.:")
    for r in sorted(unintentional, key=lambda r: -(r["deaths"] or 0))[:5]:
        print(f"  {r['injury_mechanism']:<25} {r['deaths']:>8,}")

    if args.year == "2020":
        ok = validate_against_known_total(records)
        if not ok:
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
