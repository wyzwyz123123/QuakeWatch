"""Feed validation, SQLite storage and ellipsoidal distance."""

import json
import math
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from numbers import Real
from urllib.request import Request, urlopen

import pandas as pd
from pyproj import Geod

FEED_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_month.geojson"
STATUSES = ("Pending", "In review", "Resolved")
GEOD = Geod(ellps="WGS84")
MAX_BYTES = 32 * 1024 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS ingest_runs (
    id INTEGER PRIMARY KEY, source_url TEXT NOT NULL, attempted_at TEXT NOT NULL,
    generated_ms INTEGER, status TEXT NOT NULL, received INTEGER DEFAULT 0,
    changed INTEGER DEFAULT 0, rejected INTEGER DEFAULT 0, duplicates INTEGER DEFAULT 0,
    message TEXT NOT NULL DEFAULT '', verified INTEGER, completed_at TEXT
);
CREATE TABLE IF NOT EXISTS earthquakes (
    event_id TEXT PRIMARY KEY NOT NULL, longitude REAL NOT NULL, latitude REAL NOT NULL,
    magnitude REAL, depth_km REAL, place TEXT NOT NULL, event_type TEXT NOT NULL,
    occurred_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL, detail_url TEXT,
    source_url TEXT NOT NULL, ingest_run_id INTEGER NOT NULL REFERENCES ingest_runs(id)
);
CREATE INDEX IF NOT EXISTS earthquake_time ON earthquakes(occurred_ms);
CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    latitude REAL NOT NULL, longitude REAL NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reviews (
    event_id TEXT NOT NULL REFERENCES earthquakes(event_id),
    location_id INTEGER NOT NULL REFERENCES locations(id),
    status TEXT NOT NULL CHECK(status IN ('Pending', 'In review', 'Resolved')),
    notes TEXT NOT NULL, distance_km REAL NOT NULL, radius_km REAL NOT NULL,
    location_latitude REAL NOT NULL, location_longitude REAL NOT NULL,
    event_updated_ms INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (event_id, location_id)
);
CREATE TABLE IF NOT EXISTS review_actions (
    id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, location_id INTEGER NOT NULL,
    action TEXT NOT NULL, recorded_at TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL,
    distance_km REAL NOT NULL, radius_km REAL NOT NULL, event_updated_ms INTEGER NOT NULL,
    location_latitude REAL NOT NULL, location_longitude REAL NOT NULL,
    FOREIGN KEY(event_id,location_id) REFERENCES reviews(event_id,location_id)
);
CREATE INDEX IF NOT EXISTS review_actions_task ON review_actions(event_id,location_id,id);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@contextmanager
def database(path):
    """Open one connection per operation, with commit/rollback and close."""
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def initialize(path):
    with database(path) as conn:
        conn.executescript(SCHEMA)
        conn.execute("BEGIN IMMEDIATE")
        columns = {column["name"] for column in conn.execute("PRAGMA table_info(ingest_runs)")}
        if "verified" not in columns:
            conn.execute("ALTER TABLE ingest_runs ADD COLUMN verified INTEGER")
        if "completed_at" not in columns:
            conn.execute("ALTER TABLE ingest_runs ADD COLUMN completed_at TEXT")


def number(value, label, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"Invalid {label}")
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise ValueError(f"Invalid {label}")
    return float(value)


def milliseconds(value, field):
    if type(value) is not int or not 0 <= value <= 4_102_444_800_000:
        raise ValueError(f"Invalid {field}")
    return value


def event_row(feature):
    if not isinstance(feature, dict) or feature.get("type") != "Feature":
        raise ValueError("Invalid feature")
    event_id = feature.get("id")
    if not isinstance(event_id, str) or not event_id.strip():
        raise ValueError("Missing event ID")
    geom, props = feature.get("geometry"), feature.get("properties")
    if not isinstance(geom, dict) or geom.get("type") != "Point" or not isinstance(props, dict):
        raise ValueError("Missing point or properties")
    coords = geom.get("coordinates")
    if not isinstance(coords, list) or len(coords) < 2:
        raise ValueError("Missing coordinates")
    lon = number(coords[0], "longitude", -180, 180)
    lat = number(coords[1], "latitude", -90, 90)
    depth = coords[2] if len(coords) > 2 else None
    mag = props.get("mag")
    return (
        event_id.strip(), lon, lat,
        None if mag is None else number(mag, "magnitude"),
        None if depth is None else number(depth, "depth"),
        props.get("place") if isinstance(props.get("place"), str) else "Unknown location",
        props.get("type") if isinstance(props.get("type"), str) else "unknown",
        milliseconds(props.get("time"), "event time"),
        milliseconds(props.get("updated"), "update time"),
        props.get("url") if isinstance(props.get("url"), str) else None,
    )


def parse_feed(payload):
    doc = json.loads(payload)
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection":
        raise ValueError("Expected a GeoJSON FeatureCollection")
    features, metadata = doc.get("features"), doc.get("metadata")
    if not isinstance(features, list) or not isinstance(metadata, dict):
        raise ValueError("Missing features or metadata")
    if metadata.get("status") != 200 or metadata.get("count") != len(features):
        raise ValueError("Unexpected USGS response status or feature count")
    generated = milliseconds(metadata.get("generated"), "feed generation time")
    rows, errors = {}, []
    rejected = duplicates = 0
    for i, feature in enumerate(features):
        try:
            row = event_row(feature)
        except (ValueError, OverflowError) as exc:
            rejected += 1
            if len(errors) < 3:
                errors.append(f"Feature {i + 1}: {exc}")
            continue
        prior = rows.get(row[0])
        if prior is not None:
            duplicates += 1
        if prior is None or row[8] > prior[8]:
            rows[row[0]] = row
    if features and not rows:
        raise ValueError("All features failed validation")
    return generated, len(features), list(rows.values()), rejected, duplicates, " | ".join(errors)


def fetch_usgs(url):
    request = Request(url, headers={"User-Agent": "QuakeWatchPortfolio/2.1"})
    with urlopen(request, timeout=25) as response:
        payload = response.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError("USGS response exceeded 32 MiB")
    return payload


@dataclass(frozen=True)
class RefreshResult:
    status: str
    received: int = 0
    changed: int = 0
    rejected: int = 0
    duplicates: int = 0
    message: str = ""
    verified: int = 0


UPSERT = """
INSERT INTO earthquakes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(event_id) DO UPDATE SET longitude=excluded.longitude, latitude=excluded.latitude,
    magnitude=excluded.magnitude, depth_km=excluded.depth_km, place=excluded.place,
    event_type=excluded.event_type, occurred_ms=excluded.occurred_ms,
    updated_ms=excluded.updated_ms, detail_url=excluded.detail_url,
    source_url=excluded.source_url, ingest_run_id=excluded.ingest_run_id
WHERE excluded.updated_ms > earthquakes.updated_ms
"""


def _verified_versions(conn, rows):
    """Count accepted feed versions present after the upsert in this transaction."""
    total = 0
    for offset in range(0, len(rows), 500):
        chunk = rows[offset:offset + 500]
        revision = {row[0]: row[8] for row in chunk}
        placeholders = ",".join("?" for _ in chunk)
        stored = conn.execute(
            f"SELECT event_id,updated_ms FROM earthquakes WHERE event_id IN ({placeholders})",
            tuple(revision),
        )
        total += sum(row["updated_ms"] == revision[row["event_id"]] for row in stored)
    return total


def refresh(path, fetch=fetch_usgs):
    attempted = now()
    try:
        generated, received, rows, rejected, duplicates, message = parse_feed(fetch(FEED_URL))
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        message = str(exc)
        with database(path) as conn:
            conn.execute(
                """INSERT INTO ingest_runs(source_url,attempted_at,status,message,verified,completed_at)
                   VALUES (?,?,'failed',?,0,?)""",
                (FEED_URL, attempted, message, now()),
            )
        return RefreshResult("failed", message=message)
    status = "partial" if rejected else "success"
    with database(path) as conn:
        run_id = conn.execute(
            """INSERT INTO ingest_runs(source_url,attempted_at,generated_ms,status,received,
                   rejected,duplicates,message) VALUES (?,?,?,?,?,?,?,?)""",
            (FEED_URL, attempted, generated, status, received, rejected, duplicates, message),
        ).lastrowid
        before = conn.total_changes
        conn.executemany(UPSERT, [(*row, FEED_URL, run_id) for row in rows])
        changed = conn.total_changes - before
        verified = _verified_versions(conn, rows)
        conn.execute("UPDATE ingest_runs SET changed=?,verified=?,completed_at=? WHERE id=?",
                     (changed, verified, now(), run_id))
    return RefreshResult(status, received, changed, rejected, duplicates, message, verified)


def table(path, sql, params=()):
    with database(path) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def events(path):
    return table(path, "SELECT * FROM earthquakes ORDER BY occurred_ms DESC")


def runs(path):
    return table(path, "SELECT * FROM ingest_runs ORDER BY id DESC")


@dataclass(frozen=True)
class SyncOverview:
    latest: pd.Series | None
    complete: pd.Series | None
    effective: pd.Series | None
    source_snapshot_ms: int | None


def sync_overview(history):
    """Distinguish outcome, confirmed stored data and source snapshot age."""
    ordered = history.sort_values("id", ascending=False)
    complete = ordered[ordered.status.eq("success") & ordered.generated_ms.notna()]
    # Legacy logs can prove changes, but cannot establish unchanged verified versions.
    verified = pd.to_numeric(ordered.verified).fillna(ordered.changed)
    effective = ordered[ordered.status.isin(("success", "partial")) &
                        ordered.generated_ms.notna() & verified.gt(0)]
    return SyncOverview(
        None if ordered.empty else ordered.iloc[0],
        None if complete.empty else complete.iloc[0],
        None if effective.empty else effective.iloc[0],
        None if effective.empty else int(effective.generated_ms.max()),
    )


def locations(path, include_archived=False):
    condition = "" if include_archived else "WHERE archived=0"
    return table(path, f"SELECT * FROM locations {condition} ORDER BY name")


def save_location(path, name, latitude, longitude, location_id=None):
    name = name.strip()
    if not name:
        raise ValueError("Enter a location name.")
    lat = number(latitude, "latitude", -90, 90)
    lon = number(longitude, "longitude", -180, 180)
    stamp = now()
    with database(path) as conn:
        if location_id is None:
            return conn.execute(
                "INSERT INTO locations(name,latitude,longitude,created_at,updated_at) VALUES (?,?,?,?,?)",
                (name, lat, lon, stamp, stamp),
            ).lastrowid
        changed = conn.execute(
            "UPDATE locations SET name=?,latitude=?,longitude=?,updated_at=? WHERE id=? AND archived=0",
            (name, lat, lon, stamp, location_id),
        ).rowcount
        if not changed:
            raise ValueError("Location no longer active.")
        return location_id


def archive_location(path, location_id):
    with database(path) as conn:
        conn.execute("UPDATE locations SET archived=1,updated_at=? WHERE id=?", (now(), location_id))


def nearby(frame, latitude, longitude, radius_km):
    lat = number(latitude, "latitude", -90, 90)
    lon = number(longitude, "longitude", -180, 180)
    radius = number(radius_km, "radius", 0, 20_100)
    result = frame.copy()
    if result.empty:
        return result.assign(distance_km=pd.Series(dtype=float))
    _, _, metres = GEOD.inv(
        [lon] * len(result), [lat] * len(result),
        result["longitude"].to_numpy(), result["latitude"].to_numpy(),
    )
    result["distance_km"] = metres / 1000
    return result[result["distance_km"] <= radius].sort_values("distance_km")


def _record_action(conn, event_id, location_id, action, stamp):
    conn.execute("""
        INSERT INTO review_actions(event_id,location_id,action,recorded_at,status,notes,
                                   distance_km,radius_km,event_updated_ms,location_latitude,location_longitude)
        SELECT event_id,location_id,?,?,status,notes,distance_km,radius_km,event_updated_ms,
               location_latitude,location_longitude
        FROM reviews WHERE event_id=? AND location_id=?
    """, (action, stamp, event_id, location_id))


def _current_basis(conn, event_id, location_id, active_only=True):
    event = conn.execute("SELECT * FROM earthquakes WHERE event_id=?", (event_id,)).fetchone()
    loc = conn.execute("SELECT * FROM locations WHERE id=?", (location_id,)).fetchone()
    if event is None or loc is None or (active_only and loc["archived"]):
        raise ValueError("The event or active location could not be found.")
    _, _, metres = GEOD.inv(loc["longitude"], loc["latitude"], event["longitude"], event["latitude"])
    return metres / 1000, loc["latitude"], loc["longitude"], event["updated_ms"]


def _queue(conn, event_id, location_id, radius):
    dist, lat, lon, revision = _current_basis(conn, event_id, location_id)
    if dist > radius:
        raise ValueError("The event is now outside the selected radius.")
    stamp = now()
    inserted = conn.execute(
        """INSERT INTO reviews VALUES (?,?,'Pending','',?,?,?,?,?,?,?)
           ON CONFLICT(event_id,location_id) DO NOTHING""",
        (event_id, location_id, dist, radius, lat, lon, revision, stamp, stamp),
    ).rowcount
    if inserted:
        _record_action(conn, event_id, location_id, "Queued", stamp)
    return bool(inserted)


def queue_review(path, event_id, location_id, radius_km):
    radius = number(radius_km, "radius", 0, 20_100)
    with database(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _queue(conn, event_id, location_id, radius)


def queue_batch(path, pairs, radius_km):
    """Queue valid pairs atomically and report duplicates or changed inputs."""
    radius = number(radius_km, "radius", 0, 20_100)
    added = duplicate = skipped = 0
    with database(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for event_id, location_id in pairs:
            try:
                if _queue(conn, event_id, location_id, radius):
                    added += 1
                else:
                    duplicate += 1
            except ValueError:
                skipped += 1
    return added, duplicate, skipped


def recheck_review(path, event_id, location_id):
    """Recalculate against the original radius and reopen for human review."""
    with database(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        dist, lat, lon, revision = _current_basis(conn, event_id, location_id, active_only=False)
        stamp = now()
        _record_action(conn, event_id, location_id, "Previous basis", stamp)
        changed = conn.execute("""
            UPDATE reviews SET distance_km=?,location_latitude=?,location_longitude=?,
                event_updated_ms=?,status='Pending',updated_at=? WHERE event_id=? AND location_id=?
        """, (dist, lat, lon, revision, stamp, event_id, location_id)).rowcount
        if changed:
            _record_action(conn, event_id, location_id, "Recalculated", stamp)
        return bool(changed)


def update_review(path, event_id, location_id, status, notes):
    if status not in STATUSES:
        raise ValueError("Invalid review status")
    with database(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if status == "Resolved":
            current = conn.execute("""
                SELECT r.event_updated_ms=e.updated_ms
                       AND r.location_latitude=l.latitude AND r.location_longitude=l.longitude
                FROM reviews r JOIN earthquakes e USING(event_id)
                JOIN locations l ON l.id=r.location_id
                WHERE r.event_id=? AND r.location_id=?
            """, (event_id, location_id)).fetchone()
            if current is not None and not current[0]:
                raise ValueError("Recalculate the review basis before resolving this task.")
        stamp = now()
        changed = conn.execute(
            "UPDATE reviews SET status=?,notes=?,updated_at=? WHERE event_id=? AND location_id=?",
            (status, notes, stamp, event_id, location_id),
        ).rowcount
        if changed:
            _record_action(conn, event_id, location_id, "Status or notes saved", stamp)
        return bool(changed)


def review_report(path):
    return table(path, """
        SELECT r.*,l.name AS location_name,l.archived AS location_archived,
               l.latitude AS current_location_latitude,l.longitude AS current_location_longitude,
               r.event_updated_ms <> e.updated_ms AS source_changed,
               (r.location_latitude <> l.latitude OR r.location_longitude <> l.longitude) AS location_moved,
               r.distance_km <= r.radius_km AS within_radius_at_analysis,
               CASE WHEN r.event_updated_ms <> e.updated_ms OR
                         r.location_latitude <> l.latitude OR r.location_longitude <> l.longitude
                    THEN 'Needs recheck' ELSE r.status END AS queue_status,
               e.place,e.magnitude,e.depth_km,e.occurred_ms,e.updated_ms AS latest_event_updated_ms,
               e.detail_url,e.source_url,i.attempted_at AS latest_event_ingested_at
        FROM reviews r JOIN locations l ON l.id=r.location_id
        JOIN earthquakes e ON e.event_id=r.event_id
        JOIN ingest_runs i ON i.id=e.ingest_run_id ORDER BY r.updated_at DESC
    """)


def review_actions(path, event_id, location_id):
    return table(path, """SELECT action,recorded_at,status,notes,distance_km,radius_km,
                                 event_updated_ms,location_latitude,location_longitude
                          FROM review_actions WHERE event_id=? AND location_id=? ORDER BY id DESC""",
                 (event_id, location_id))


def report_csv(frame):
    export = frame.copy()
    for column in ("occurred_ms", "event_updated_ms", "latest_event_updated_ms"):
        export[column.replace("_ms", "_utc")] = pd.to_datetime(
            export.pop(column), unit="ms", utc=True
        ).dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    # Protect spreadsheet users against formula interpretation of user text.
    for col in ("location_name", "notes", "place", "event_id", "detail_url"):
        export[col] = export[col].map(
            lambda v: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
        )
    return export.to_csv(index=False).encode("utf-8-sig")
