"""Atlas filters, equal-area aggregation and WGS84 search geometry."""

import math

import numpy as np
import pandas as pd

from .core import GEOD, nearby, number

HOUR_MS = 3_600_000
WINDOWS = {"Past 30 days": 720, "Past 7 days": 168, "Past 24 hours": 24}
# Descriptive viewports, not administrative boundaries. Pacific crosses 180°.
REGIONS = {
    "Global": (-180, -90, 180, 90, 0, 0, 0.65),
    "North America": (-170, 5, -50, 80, -114, 37, 2.0),
    "South America": (-90, -60, -30, 15, -64, -24, 2.2),
    "Europe and Africa": (-35, -42, 55, 75, 16, 20, 1.8),
    "Asia": (45, -12, 170, 80, 106, 34, 1.9),
    "Pacific": (125, -60, -105, 65, 178, 4, 1.7),
}
DEMO_CITIES = (
    ("[Demo] Tokyo", 35.6762, 139.6503),
    ("[Demo] San Francisco", 37.7749, -122.4194),
    ("[Demo] Santiago", -33.4489, -70.6693),
)


def filter_events(frame, as_of, hours, min_mag, depth_min, depth_max,
                  region="Global", include_other=False, include_unknown=False):
    west, south, east, north, *_ = REGIONS[region]
    lon, lat = frame.longitude, frame.latitude
    in_lon = lon.between(west, east) if west <= east else lon.ge(west) | lon.le(east)
    mag = frame.magnitude.ge(min_mag)
    depth = frame.depth_km.between(depth_min, depth_max)
    if include_unknown:
        mag = mag | frame.magnitude.isna()
        depth = depth | frame.depth_km.isna()
    mask = frame.occurred_ms.between(as_of - hours * HOUR_MS, as_of)
    mask = mask & in_lon & lat.between(south, north) & mag & depth
    if not include_other:
        mask = mask & frame.event_type.eq("earthquake")
    return frame[mask]


def density_cells(frame):
    """Counts in approximately equal-area spherical cells, about 236,000 km²."""
    nx, ny = 72, 30
    x = np.floor((frame.longitude.to_numpy() + 180) * nx / 360).astype(int).clip(0, nx - 1)
    y = np.floor((np.sin(np.radians(frame.latitude.to_numpy())) + 1) * ny / 2).astype(int).clip(0, ny - 1)
    counts = pd.DataFrame({"x": x, "y": y}).value_counts()
    cells = []
    for (ix, iy), count in counts.items():
        west, east = ix * 360 / nx - 180, (ix + 1) * 360 / nx - 180
        south = math.degrees(math.asin(iy * 2 / ny - 1))
        north = math.degrees(math.asin((iy + 1) * 2 / ny - 1))
        cells.append({
            "polygon": [[west, south], [east, south], [east, north], [west, north], [west, south]],
            "count": int(count),
            "label": f"{count:,} matching events in this cell",
            "color": density_color(int(count)),
        })
    return cells


def density_color(count):
    bands = ((4, [170, 190, 174, 190]), (19, [89, 133, 124, 212]),
             (79, [230, 171, 84, 218]), (math.inf, [207, 84, 57, 220]))
    return next(color for upper, color in bands if count <= upper)


def boundary_paths(latitude, longitude, radius_km, vertices=180):
    """Sample the geodesic locus, then split segments that cross ±180°."""
    lat = number(latitude, "latitude", -90, 90)
    lon = number(longitude, "longitude", -180, 180)
    radius = number(radius_km, "map radius", 0, 10_000)
    bearings = np.linspace(0, 360, vertices + 1)
    x, y, _ = GEOD.fwd(np.full(vertices + 1, lon), np.full(vertices + 1, lat),
                        bearings, np.full(vertices + 1, radius * 1000))
    points = [[float(a), float(b)] for a, b in zip(x, y)]
    paths = [[points[0]]]
    for p, q in zip(points, points[1:]):
        delta = q[0] - p[0]
        if abs(delta) > 180:
            edge = -180 if delta > 0 else 180
            shifted = q[0] - math.copysign(360, delta)
            fraction = (edge - p[0]) / (shifted - p[0]) if shifted != p[0] else 0
            seam_lat = p[1] + fraction * (q[1] - p[1])
            paths[-1].append([edge, seam_lat])
            paths.append([[-edge, seam_lat]])
        paths[-1].append(q)
    return paths


def batch_analysis(frame, saved, radius_km):
    """Run one radius and event filter consistently across active locations."""
    summaries, matches = [], {}
    for loc in saved.itertuples(index=False):
        candidates = nearby(frame, loc.latitude, loc.longitude, radius_km)
        matches[int(loc.id)] = candidates
        summaries.append({
            "location": loc.name,
            "events": len(candidates),
            "nearest_km": candidates.distance_km.min(),
            "max_magnitude": candidates.magnitude.max(),
        })
    return pd.DataFrame(summaries, columns=["location", "events", "nearest_km", "max_magnitude"]), matches
