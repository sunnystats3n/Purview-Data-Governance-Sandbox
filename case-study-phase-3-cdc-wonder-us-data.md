# Phase 3 — National Injury Mortality Data: CDC WONDER (United States)

**Author:** Ogbonnaya Nzie Ezichi
**Context:** Self-directed practice exercise, December 2026
**Scope note:** Built on real, publicly published Centers for Disease Control and Prevention (CDC) WONDER mortality data (Underlying Cause of Death, 1999-2020). This is public, aggregate, statistical disclosure-controlled data -- no patient-level records, not PHI. **Unlike Phases 1-2, this phase has no Microsoft Purview component.** The Azure student-trial subscription those phases used expired on graduation and could not be renewed; rather than let that stop the work, this phase continues the same injury-epidemiology data-quality thread on a different, Azure-independent engineering surface: acquiring and validating real government mortality data directly through CDC's own documented API.
**Continuity:** Phases 1-2 built and governed a Canadian (CIHI) injury-hospitalization dataset in Microsoft Purview. This phase is the United States counterpart in subject matter (injury mortality, not hospitalization) and in rigor (hands-on verification, not assumption), using a different country's data and a different technical surface.

---

## 1. Objective

Phases 1-2 asked whether a *published* statistical table could be taken through a full raw-to-curated pipeline with defensible, evidenced decisions. This phase asks the same question of a *queryable API* instead of a static file: can a real federal mortality database be queried programmatically, by its own documented mechanism, and can the result be trusted -- not assumed correct because it came back with HTTP 200, but actually checked against something independent?

The answer involved three genuine mistakes, caught by exactly that checking, before the data could be trusted. That process is the substance of this phase.

## 2. Data Source

**Source:** Centers for Disease Control and Prevention (CDC), National Center for Health Statistics (NCHS), WONDER online database, "Underlying Cause of Death, 1999-2020," queried via CDC's documented `request_xml` web-service API (not by scraping the interactive HTML form).

**Access terms:** use of this data implies consent to NCHS's data use restrictions under the Public Health Service Act (42 U.S.C. 242m(d)): statistical reporting and analysis only, no attempt at re-identification, and -- the restriction most relevant to data engineering -- never present a death count of 9 or fewer (CDC's own small-cell suppression threshold, the same structural concern as CIHI's `x`-marked suppressed cells in Phase 2).

## 3. What Was Built

| Artifact | Status |
|---|---|
| `fetch_national_injury_mortality.py` | Script implementing the verified, working query and parse logic |
| `tests/test_fetch.py` | 11 offline unit tests against a genuine (trimmed) response fixture -- no network dependency |
| `national_injury_mortality_2020.csv` | Real fetched output: national U.S. unintentional/suicide/homicide/undetermined/legal-intervention injury deaths by mechanism, 2020 |
| `raw_response_2020.xml` | The underlying raw API response, kept for provenance (this data is U.S. government work and is public domain -- unlike CIHI's materials, it can be committed directly, no synthetic-fixture workaround needed) |

## 4. Troubleshooting Narrative

Three real mistakes came up, in sequence, each caught only by checking the output against something independent of the query itself rather than trusting a successful HTTP response.

### 4.1 The automated API refuses sub-national geography -- by design, not by bug

The first attempts grouped results by U.S. state, mirroring Phase 2's province-level CIHI breakdown. Every such query failed identically, regardless of which other parameters were changed, with:

> "Only national data are available for this dataset when using the WONDER web service. Please check that your query does not group results by region, division, state, county or urbanization... For more information please contact CDC WONDER customer support."

This is a deliberate policy restriction -- almost certainly to prevent automated bulk-extraction of small-geography mortality data that the interactive web UI's logged, rate-limited, human-"I Agree"-gated session is designed to discourage. The interactive UI does permit state-level breakdowns; the automated API does not. This phase proceeds at the national level only, as a direct consequence.

### 4.2 A value filter with no matching filter parameter silently does nothing

CDC's official example query (`Example2`, published at `wonder.cdc.gov/wonder/help/api-examples/D76_Example2-req.xml`) was used as the starting template. Setting `V_D76.V22` (Injury Intent) to `"1"` (Unintentional) alone, without using Intent as a group-by dimension, produced a Firearm death count of 45,222 for 2020 -- which turned out, on checking, to be the well-known *all-intents-combined* total for that year (the highest ever recorded by the CDC at the time), not an unintentional-only subset. Real unintentional firearm deaths run in the hundreds annually, not the tens of thousands.

**Diagnosis:** fields like Injury Intent that have a `V_` (value) parameter but no corresponding `F_` (filter) parameter in this schema do not actually restrict the query when set alone -- they must be promoted to a `B_` group-by dimension to have any effect. In hindsight, this is exactly how CDC's own example was already structured (grouping by Intent *and* Mechanism together); the mistake was changing away from that pattern without understanding why it was there.

**Fix:** set `B_1` = Injury Intent, `B_2` = Injury Mechanism, and filter to the `Unintentional` rows in the parsed output afterward, rather than relying on an un-paired `V_` field to filter server-side.

### 4.3 The template's age default was never "All Ages"

The `Example2` template was evidently built for an infant-mortality demonstration: its active age control was "Single-Year Ages," set to value `"0"`. That value is **not** a sentinel for "All Ages" (that sentinel is the literal string `"*All*"`) -- it is the code for "< 1 year." Every count pulled before this was caught would have been restricted to infant deaths only, silently, with no error raised.

**Fix:** explicitly switch the active age control to "Ten-Year Age Groups" (`D76.V5`) with its real All-Ages value, confirmed directly from the live request form's own option list rather than assumed by pattern-matching against other fields (which is exactly how this mistake was made the first time: a very similar field's "All Ages" option legitimately does use `"0"`-style... no -- in fact it uses `"*All*"` too, consistently; the actual root cause was never checking the *specific* field's option value at all before using it).

### 4.4 A fourth, smaller finding: suppressed/zero rows are hidden by default, and the API will leak a raw SQL error

`Example2`'s template has no `O_show_suppressed` or `O_show_zeros` parameter at all -- omitting them is equivalent to leaving the interactive form's corresponding checkboxes unchecked, which hides small-cell-suppressed and zero-count rows rather than showing them explicitly. Consistent with Phase 2's handling of CIHI's `x`-marked cells, both are now added explicitly to every request (`true`), so suppression is preserved as an explicit fact, never silently dropped.

Separately, submitting a query with no group-by dimension set at all (`B_1 = B_2 = "*None*"`) did not return a validation error -- it returned `Incorrect syntax near the keyword 'select'`, a raw backend SQL error leaking through the API's error-handling layer. Not something this phase needed to work around (a query needs at least one dimension to be meaningful anyway), but worth recording as a genuine platform defect, the same spirit as Phase 2's reproducible Purview glossary-picker bug.

## 5. Validation

Rather than trust the corrected query because it "looked more plausible," the result was checked against an independent, citable external figure: total firearm deaths across *all* intents, United States, 2020, per CDC/NVSS data as reported by Johns Hopkins Bloomberg School of Public Health's *"A Year in Review: 2020 Gun Deaths in the U.S."* ([publichealth.jhu.edu](https://publichealth.jhu.edu/sites/default/files/2022-05/2020-gun-deaths-in-the-us-4-28-2022-b.pdf)), which reports 45,222 -- "the highest number ever recorded by the CDC" at the time.

Summing this phase's own corrected, intent-disaggregated Firearm rows (Unintentional 535 + Suicide 24,292 + Homicide 19,384 + Undetermined 400 + Legal Intervention/Operations of War 611) gives **45,222** -- an exact match, and the same figure that had earlier, wrongly, appeared as a single value under "Unintentional" alone. This reconciliation is encoded as an automated check in the script (`validate_against_known_total`), covered by its own test, including a test that deliberately corrupts one value to confirm the check actually fails when it should.

## 6. Skills This Demonstrates

- Treating a successful HTTP response as a starting point for verification, not an endorsement of correctness -- three genuine errors (geographic restriction, silent non-filtering, wrong age default) were caught only because the numbers were checked against independent reference points, not because anything errored.
- Reverse-engineering an undocumented API constraint (platform messages, not guesswork) and adapting the query design to work correctly within it, rather than treating the restriction as a dead end.
- Closed-loop validation against a citable, independent external source, with the check itself encoded as an automated, tested assertion -- not a one-off manual comparison that could silently go stale.
- Recognizing and correctly handling small-cell statistical disclosure control (CDC's own convention, structurally identical to CIHI's in Phase 2), rather than treating suppressed/hidden rows as an inconvenience to work around.
- Working entirely within a government data provider's documented access terms: using the sanctioned `request_xml` API rather than scraping the interactive form, and respecting the platform's access restrictions (national-only) rather than attempting to circumvent them.

## 7. Known Limitations / What This Does *Not* Demonstrate

This phase has no governance-platform component at all (no Purview, no data catalog, no glossary, no lineage) -- see the scope note above for why. It is a data-acquisition-and-validation exercise, not a cataloging one. Sub-national detail (state, county) was never obtained, since the automated API does not permit it; a state-level breakdown would require either the interactive web UI directly (manually, by a human, under its own logged session) or a different CDC data product. Only one year (2020) and one cause grouping (Injury Intent x Mechanism) were pulled; the script is parameterized by year but has not been run across a range of years or validated against other grouping combinations.

## 8. Open Items

- Decide whether to acquire a new Azure subscription to resume Purview-based governance work on this or other health datasets, now that the student trial has lapsed -- not pursued as part of this phase.
- If sub-national detail is ever needed, pursue it through CDC WONDER's interactive web UI directly (a human session, not automated), which does permit state-level queries.

## 9. Next Steps

1. Extend the same script across multiple years to look at trend, not just a single year's snapshot -- the script is already parameterized for this.
2. Apply the same validate-before-trust discipline to the SEER case-level survival data request (in progress separately), where the stakes of an unnoticed error (e.g. a silent age or cohort restriction, as happened here) would be considerably higher.
