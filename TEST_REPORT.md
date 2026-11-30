# QuakeWatch V2.1 local test record

**Date:** 2026-11-28 (Asia/Shanghai). **Environment:** Windows, Python 3.12.10, clean virtual environment created with `python -m venv .venv`, project files extracted from the release candidate.

These are results recorded during the local release check. The automated checks in `tests/` can be rerun; the browser observations below are a record of that session, not a scripted acceptance test in this repository.

## Results recorded for V2.1

| Check | Run | Passed | Failed | Observed evidence |
| --- | ---: | ---: | ---: | --- |
| Automated regression suite | 14 | 14 | 0 | `python -m unittest discover -s tests -v` finished in 2.537 s |
| Live USGS workflow | 1 | 1 | 0 | 9,466 unique events, including 9,160 earthquakes. Event `nc75470721` was selected, queued, resolved and exported. One CSV row was parsed and checked. The refresh through first render took 4.38 s in this run. |
| Archived public mini-catalog workflow | 1 | 1 | 0 | Three actual archived features. Event `ci41581016` matched and produced one verified CSV row. |
| Local browser walkthrough | 1 | 1 | 0 | Edge on the clean installation created an empty database, refreshed 9,468 verified rows, selected USGS map event `us6000ucij`, and downloaded one review for `nc75470741`. This was observed manually and has no replay script in the package. |
| Dependency consistency | 1 | 1 | 0 | `pip check` reported no broken requirements. |
| Git ignore check | 19 | 19 | 0 | Local checks covered credentials, environment, private and runtime data, exports and bulky files. The public map, mini-catalog and portable configuration remained visible. The individual check commands are not included. |

The regression suite covers validation, deduplication, recent and stale revisions, network and malformed-response safety, WGS84 radius boundaries, antimeridian, density count preservation, batch matching, reviews, CSV and migration. The partial-only scenario checks the actual Streamlit warning and effective time, along with the absence of a complete time.

`Success` records a complete response. `Partial` retains its rejection warning. A run advances the effective clock only when it proves a committed exact revision or, for legacy logs, an actual committed change. A failed or unverified run preserves previously published effective time and catalog data.

## Reproducibility and release check

The clean installation used the pinned requirements in the extracted package. The portable basemap, example and configuration are included. A source scan found no machine-specific absolute paths or checked credential signatures. The release archive is built from an explicit allowlist and contains no virtual environment, runtime database, private location data, exports or full USGS download.

The local Edge walkthrough used the README launch command on a test port and captured the Atlas, density, proximity and operations views. It also checked the separate complete and effective times after the first real refresh. The moved-location and event-revision cases are covered by automated regression tests.

The existing local database was backed up and checked separately. SQLite integrity was `ok`, the foreign key check returned no violations, and table row counts were unchanged by the migration.

Streamlit Community Cloud was reviewed using its official documentation. It was not deployed or network-tested on that service.

For test commands, see [README.md](README.md).
