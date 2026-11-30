# Source and license notices

## Project code

Project code and documentation by Wang Yuzhe are released under the [MIT License](LICENSE). This license does not cover third-party data, map material or dependencies.

## Data and map

- Earthquake event data courtesy of the U.S. Geological Survey. The app reads the [USGS monthly feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_month.geojson). Most USGS-produced materials are publicly reusable. USGS asks for acknowledgment and identifies third-party exceptions. See the [USGS credit guidance](https://www.usgs.gov/information-policies-and-instructions/acknowledging-or-crediting-usgs). The included [mini-catalog](examples/usgs-mini.geojson) contains three unmodified event features from the 2026-11-28 10:06:41 UTC feed snapshot with subset metadata. It is archival evidence and is never loaded as live data.
- Made with Natural Earth. The bundled 1:110m land geometry comes from the [Natural Earth v5.1.2 vector distribution](https://github.com/nvkelso/natural-earth-vector/tree/v5.1.2/geojson). Natural Earth publishes this map data as public domain. See its [terms](https://www.naturalearthdata.com/about/terms-of-use/).
- The screenshots were produced locally with the USGS catalog, approximate public demo city centres and a review created for the test. No private address is required to reproduce them.

## Runtime dependencies

The installed distributions retain their own notices. They are resolved by pip and their files are outside the release archive.

| Dependency | Upstream licensing information |
| --- | --- |
| pandas | [BSD 3-Clause](https://github.com/pandas-dev/pandas/blob/main/LICENSE) |
| NumPy | [BSD 3-Clause and bundled notices](https://github.com/numpy/numpy/blob/main/LICENSE.txt). Installed wheel metadata declares additional 0BSD, MIT, Zlib and CC0 components. |
| PyProj | [MIT and bundled PROJ notice](https://github.com/pyproj4/pyproj/blob/main/LICENSE). See the installed distribution for both notices. |
| Streamlit | [Apache 2.0](https://github.com/streamlit/streamlit/blob/develop/LICENSE) |
| pydeck | [Apache 2.0](https://github.com/visgl/deck.gl/blob/master/bindings/pydeck/LICENSE.txt), confirmed in the installed 0.9.3 wheel |
| deck.gl browser components | [Upstream repository license and notices](https://github.com/visgl/deck.gl/blob/master/LICENSE). The app uses the bundle distributed with Streamlit. |

Transitive packages also retain their own license terms. The project MIT license does not apply to these dependencies, the USGS data or the base map.
