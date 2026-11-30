"""Small, offline base map and analysis layers for deck.gl."""

import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import pydeck as pdk

from . import spatial

BANDS = (
    ("M < 2", 2.0, 2.0, [82, 127, 120, 120]),
    ("M 2–3.9", 4.0, 2.4, [69, 128, 113, 145]),
    ("M 4–4.9", 5.0, 3.4, [230, 171, 84, 190]),
    ("M 5–5.9", 6.0, 4.7, [207, 84, 57, 220]),
    ("M ≥ 6", math.inf, 6.5, [153, 42, 30, 240]),
)
UNKNOWN = ("Unknown", 0, 2.8, [111, 115, 121, 170])


@lru_cache(maxsize=1)
def land():
    path = Path(__file__).resolve().parents[1] / "assets" / "land.geojson"
    return json.loads(path.read_text(encoding="utf-8"))


def base_layers():
    graticule = (
        [{"path": [[lon, -85], [lon, 85]]} for lon in range(-180, 181, 30)]
        + [{"path": [[lon, lat] for lon in range(-180, 181, 10)]} for lat in range(-60, 61, 30)]
    )
    return [
        pdk.Layer("GeoJsonLayer", land(), id="land", filled=True, stroked=True,
                  get_fill_color=[221, 224, 211, 255], get_line_color=[137, 159, 148, 230],
                  line_width_min_pixels=0.6),
        pdk.Layer("PathLayer", graticule, id="grid", get_path="path",
                  get_color=[95, 125, 119, 72], width_min_pixels=0.6),
    ]


def band(magnitude):
    return UNKNOWN if magnitude is None or not math.isfinite(magnitude) else next(
        item for item in BANDS if magnitude < item[1]
    )


def event_layer(frame):
    dots = []
    for item in frame.sort_values("magnitude", na_position="first").itertuples(index=False):
        label, _, radius, color = band(item.magnitude)
        dots.append({
            "event_id": item.event_id, "position": [item.longitude, item.latitude],
            "radius": radius, "color": color, "label": item.place,
            "value": "Magnitude unknown" if label == "Unknown" else f"M {item.magnitude:.2f}",
            "origin": datetime.fromtimestamp(item.occurred_ms / 1000, timezone.utc).strftime("%d %b %Y %H:%M UTC"),
            "depth": "Depth unknown" if item.depth_km is None or not math.isfinite(item.depth_km)
            else f"{item.depth_km:.1f} km deep",
        })
    return pdk.Layer("ScatterplotLayer", dots, id="events", get_position="position", get_radius="radius",
                     radius_units="'pixels'", radius_min_pixels=2, radius_max_pixels=8,
                     get_fill_color="color", pickable=True, auto_highlight=True)


def deck(frame, mode="Event Map", region="Global", location=None, radius=0):
    *_, lon, lat, zoom = spatial.REGIONS[region]
    layers = base_layers()
    if mode == "Density Map":
        layers.append(pdk.Layer("PolygonLayer", spatial.density_cells(frame), id="density",
                                get_polygon="polygon", get_fill_color="color", stroked=True,
                                get_line_color=[60, 87, 83, 145], line_width_min_pixels=0.6, pickable=True))
    else:
        layers.append(event_layer(frame))
    if location is not None:
        lat, lon = float(location.latitude), float(location.longitude)
        zoom = max(0.8, min(9, math.log2(6500 / max(radius, 1))))
        if radius <= 10_000:
            ring = [{"path": path} for path in spatial.boundary_paths(lat, lon, radius)]
            layers.append(pdk.Layer("PathLayer", ring, id="radius", get_path="path", width_min_pixels=2,
                                    get_color=[25, 44, 48, 240]))
        layers.append(pdk.Layer(
            "ScatterplotLayer", [{"position": [lon, lat], "label": location["name"], "value": "Saved location"}],
            id="location", get_position="position", get_radius=7, radius_units="'pixels'",
            radius_min_pixels=7, radius_max_pixels=7,
            get_fill_color=[25, 44, 48, 235], stroked=True, get_line_color=[244, 242, 235, 255],
            line_width_min_pixels=2, pickable=True,
        ))
    tooltip = {"text": "{label}\n{value}"} if mode != "Event Map" else {
        "html": '<div class="qw-event-tip" data-id="{event_id}" data-time="{origin}" data-depth="{depth}">'
                '<strong>{label}</strong><br><span>{value}</span></div>',
    }
    return pdk.Deck(
        layers=layers, initial_view_state=pdk.ViewState(longitude=lon, latitude=max(-84, min(84, lat)),
                                                        zoom=zoom, min_zoom=0, max_zoom=13),
        views=[pdk.View(type="MapView", controller=True, repeat=region == "Pacific" or location is not None)],
        # Streamlit's explicit blank-style sentinel prevents its fallback tile layer.
        map_provider=None, map_style="__MAP_STYLE__", tooltip=tooltip,
    )
