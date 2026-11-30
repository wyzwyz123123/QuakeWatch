# QuakeWatch

QuakeWatch is a small GIS and information systems portfolio project. It turns the public USGS earthquake catalog into a local review queue for places you choose to monitor. It helps identify events for follow-up; it does not predict earthquakes, estimate damage or issue alerts.

![QuakeWatch Seismic Atlas showing USGS events](assets/screenshots/01-seismic-atlas.png)

## What it does

An organization with locations in several cities may need to find nearby reported earthquakes and record which ones it has checked. QuakeWatch connects three steps:

1. **Explore:** refresh the USGS monthly feed and filter events by date, magnitude, depth and broad region. Inspect the event map, density view, charts and catalog.
2. **Compare:** save locations and find reported epicenters within a chosen radius. PyProj calculates surface distance on the WGS84 ellipsoid, including across the 180° meridian.
3. **Review:** queue event–location pairs, record notes and status, flag reviews when the source event or saved coordinates change, and export a CSV with source links.

The analysis uses epicenter distance for screening. A nearby epicenter alone says nothing conclusive about shaking or damage at a site.

### Screenshots

[Density view](assets/screenshots/01b-density-map.png) · [Location comparison](assets/screenshots/02-spatial-intelligence.png) · [Review operations](assets/screenshots/03-review-operations.png)

## How it works

The Streamlit interface is in `app.py`. `quakewatch/core.py` validates the feed and stores events, refresh history, locations, reviews and review actions in SQLite. `quakewatch/spatial.py` handles filtering, distance search, density aggregation and search boundaries; `quakewatch/maps.py` renders the map layers. The repository includes a local Natural Earth basemap, a three-event USGS example and automated tests.

```mermaid
flowchart LR
    USGS[USGS monthly GeoJSON] --> Validate[Validate and deduplicate]
    Validate --> DB[(SQLite)]
    DB --> Atlas[Explore events]
    DB --> Spatial[Compare saved locations]
    Spatial --> Review[Review queue]
    Review --> DB
    Review --> CSV[CSV export]
```

On refresh, valid newer event revisions are saved without clearing the existing catalog. Failed fetches leave existing events available. A feed containing malformed features is marked **Partial**; the interface distinguishes the latest attempt, latest complete refresh and latest refresh confirmed to contain stored data. Reviews keep their original distance and source revision until a user recalculates them.

## Run locally

Use Python 3.12 and run these commands from the project directory. Internet access is needed for a live USGS refresh; the bundled basemap needs no online map tiles.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

On macOS or Linux, replace `.venv\Scripts\python.exe` with `.venv/bin/python`. Open the local address printed by Streamlit, select **Refresh USGS feed**, then add a saved location or use the approximate public demo city centers. The app creates a local SQLite database on first use. Set `QUAKEWATCH_DB` to a private writable path if you want to keep it outside the repository.

## Check the project

After installing the requirements, run the regression suite or replay the bundled three-event example:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe -m tests.check_live --snapshot examples/usgs-mini.geojson
```

For a new live-feed check, omit `--snapshot`. It downloads current USGS data, so results and counts will change. These checks exercise the application with a temporary database. See [the recorded release checks](TEST_REPORT.md) for the results observed on 28 November 2026.

## Scope and limitations

- USGS reporting coverage and revisions vary. The monthly feed is not a complete historical archive; the local database only retains events received during refreshes.
- The density grid counts reported events in approximately equal-area spherical cells. It does not measure hazard or exposure.
- The app has no login, background polling or shared-user access controls. It is intended for local exploration and demonstration. Use public demo locations if running it in a shared environment.
- Community Cloud deployment was documented but not tested for this release. Local SQLite storage there should be treated as disposable.

## My contribution and AI use

I chose the problem and defined the explore–compare–review workflow, the spatial screening method, and the checks needed for a traceable review. I used AI assistance for implementation, tests and documentation. The repository includes the code and runnable checks so the behavior can be inspected independently.

## Credits and license

Earthquake data: [U.S. Geological Survey monthly feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_month.geojson) ([format](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php), [credit guidance](https://www.usgs.gov/information-policies-and-instructions/acknowledging-or-crediting-usgs)). Basemap: [Natural Earth 1:110m land polygons](https://github.com/nvkelso/natural-earth-vector/tree/v5.1.2/geojson). Project code and documentation are released under the [MIT License](LICENSE); data, map material and dependencies retain their own terms. See [third-party notices](THIRD_PARTY_NOTICES.md).
