"""QuakeWatch V2.1 Streamlit entry point."""
import html
import os
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

from quakewatch import core, maps, spatial

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("QUAKEWATCH_DB", ROOT / "quakewatch.sqlite"))
PAGES = ("Seismic Atlas", "Spatial Intelligence", "Review & Data Operations")
QUEUE = ("All", "Pending", "In review", "Resolved", "Needs recheck")
INK, GREEN, ORANGE = "#192C30", "#527F78", "#CF5439"


def utc(ms):
    return pd.to_datetime(ms, unit="ms", utc=True)


def utc_label(ms):
    return utc(ms).strftime("%d %b %Y · %H:%M UTC")


def masthead():
    st.html((ROOT / "assets" / "atlas.css").read_text(encoding="utf-8"))
    st.html("""
        <div class="qw-masthead">
          <div class="qw-brand"><span class="qw-mark" aria-hidden="true">∿</span>QuakeWatch</div>
          <div class="qw-edition">Modern Seismic Atlas &nbsp; / &nbsp; V2.1</div>
        </div>
    """)


def hero(title, description):
    st.html(f'<div class="qw-hero"><h1>{title}</h1><p>{description}</p></div>')


def notice(message):
    st.session_state.qw_message = message
    st.rerun()


def event_table(frame):
    show = frame.assign(occurred_utc=utc(frame.occurred_ms), updated_utc=utc(frame.updated_ms))
    columns = ["event_id", "place", "magnitude", "depth_km", "occurred_utc",
               "latitude", "longitude", "event_type", "updated_utc", "detail_url"]
    if "distance_km" in show:
        columns.insert(2, "distance_km")
    st.dataframe(show[columns], hide_index=True, height=330, column_config={
        "event_id": "USGS ID", "place": "Place",
        "magnitude": st.column_config.NumberColumn("Magnitude", format="%.2f"),
        "depth_km": st.column_config.NumberColumn("Depth (km)", format="%.1f"),
        "distance_km": st.column_config.NumberColumn("Distance (km)", format="%.2f"),
        "detail_url": st.column_config.LinkColumn("Source", display_text="USGS ↗"),
        "occurred_utc": "Origin time (UTC)", "updated_utc": "Revision (UTC)",
    })


def legend(mode):
    if mode == "Density Map":
        items = [(name, spatial.density_color(count), 11, "2px")
                 for name, count in [("1–4", 1), ("5–19", 5), ("20–79", 20), ("80+", 80)]]
        title = "Events per cell"
        note = "Cells have approximately equal surface area (~236,000 km²). Counts reflect the catalog, not hazard or risk."
    else:
        items = [(name, color, radius * 2, "50%") for name, _, radius, color in (*maps.BANDS, maps.UNKNOWN)]
        title = "Magnitude"
        note = "Marker size encodes magnitude. Search outlines show surface distance in kilometres."
        if mode == "Proximity Map":
            items.append(("Saved location", [25, 44, 48, 235], 13, "50%"))
    symbols = "".join(
        f'<span><i class="qw-symbol" style="width:{size}px;height:{size}px;border-radius:{shape};'
        f'background:rgba({r},{g},{b},{alpha/255:.3f})"></i>{label}</span>'
        for label, (r, g, b, alpha), size, shape in items
    )
    st.html(f'<div class="qw-legend"><b>{title}</b>{symbols}</div>')
    st.caption(f"{note}  •  Event data: U.S. Geological Survey. Basemap: Natural Earth.")


def filters(frame, as_of, prefix, use_region=False):
    cols = st.columns([1.12, 1, 1.3] if not use_region else [1.17, .9, 1.28, 1.03])
    windows = (*spatial.WINDOWS, "Custom dates")
    window = cols[0].selectbox("Time window (UTC)", windows, key=f"{prefix}_time")
    min_mag = cols[1].number_input("Minimum magnitude", -5.0, 12.0, 0.0, .5, key=f"{prefix}_mag")
    depths = cols[2].slider("Depth range (km)", -15, 800, (-15, 800), step=5, key=f"{prefix}_depth")
    region = cols[3].selectbox("Region", tuple(spatial.REGIONS), key=f"{prefix}_region") if use_region else "Global"
    extra = st.columns(2)
    inc_other = extra[0].checkbox("Include other USGS event types", key=f"{prefix}_types")
    inc_unknown = extra[1].checkbox("Include unknown magnitude or depth", True, key=f"{prefix}_unknown")
    if window == "Custom dates":
        end = utc(as_of).date()
        start = (utc(as_of) - pd.Timedelta(days=29)).date()
        dates = st.date_input("Timeline range (UTC)", (start, end), min_value=start, max_value=end,
                              key=f"{prefix}_dates")
        if len(dates) != 2:
            return frame.iloc[:0], region
        lower_ms = pd.Timestamp(dates[0], tz="UTC").value // 1_000_000
        upper_ms = (pd.Timestamp(dates[1], tz="UTC") + pd.Timedelta(days=1)).value // 1_000_000 - 1
        visible = spatial.filter_events(frame, as_of, 720, min_mag, *depths, region, inc_other, inc_unknown)
        return visible[visible.occurred_ms.between(lower_ms, upper_ms)], region
    return spatial.filter_events(frame, as_of, spatial.WINDOWS[window], min_mag, *depths,
                                 region, inc_other, inc_unknown), region


def distribution(data, breaks, labels):
    bins = pd.cut(data, breaks, labels=labels, right=False)
    counts = bins.value_counts(sort=False)
    if data.isna().any():
        counts.loc["Unknown"] = data.isna().sum()
    return counts.rename("Events")


def show_event(visible, event_id):
    event = visible.loc[visible.event_id.eq(event_id)]
    if event.empty:
        return
    row = event.iloc[0]
    with st.container(border=True):
        st.text(row.place)
        mag = "Unknown" if pd.isna(row.magnitude) else f"M {row.magnitude:.2f}"
        depth = "Unknown depth" if pd.isna(row.depth_km) else f"{row.depth_km:.1f} km deep"
        st.caption(f"{row.event_id}  ·  {mag}  ·  {depth}  ·  {utc_label(row.occurred_ms)}")
        if row.detail_url:
            st.link_button("Open original USGS event", row.detail_url)


def atlas(frame, as_of, history):
    hero("Seismic Atlas", "Explore where earthquakes were recorded, how activity changed over time, and which events warrant a closer look.")
    if as_of is None:
        st.info("Select Refresh USGS feed to load the first catalog snapshot.")
        return
    visible, region = filters(frame, as_of, "atlas", use_region=True)
    known = visible.magnitude.dropna()
    a, b, c, d = st.columns([1, 1, 1, 1.4])
    a.metric("Matching events", f"{len(visible):,}")
    b.metric("Largest magnitude", "—" if known.empty else f"{known.max():.2f}")
    c.metric("M5.0+ events", f"{known.ge(5).sum():,}")
    d.metric("Last synchronization", str(history.iloc[0].status).title())
    mode_col, expand_col = st.columns([3, 1])
    mode = mode_col.radio("Map view", ("Event Map", "Density Map"), horizontal=True, label_visibility="collapsed")
    full = expand_col.toggle("Expand map")
    chart = maps.deck(visible, mode, region)
    if mode == "Event Map":
        st.pydeck_chart(chart, height=740 if full else 535, key=f"atlas_map_{region}",
                        alt="World map of earthquake epicenters by magnitude")
        st.html((ROOT / "assets" / "map_interaction.html").read_text(encoding="utf-8"),
                unsafe_allow_javascript=True)
    else:
        st.pydeck_chart(chart, height=740 if full else 535, alt="Earthquake counts by equal-area cell")
    legend(mode)
    if visible.empty:
        st.info("No events match these filters.")
        return
    with st.expander("Time trend and distributions", expanded=True):
        t, m, d = st.columns([1.4, 1, 1])
        with t:
            st.markdown("**Daily activity · UTC**")
            dates = utc(visible.occurred_ms).dt.floor("D")
            counts = dates.value_counts().sort_index()
            counts = counts.reindex(pd.date_range(counts.index[0], counts.index[-1], freq="D"), fill_value=0)
            st.bar_chart(counts.rename("Events"), height=190, color=GREEN)
        with m:
            st.markdown("**Magnitude distribution**")
            st.bar_chart(distribution(visible.magnitude, [-float("inf"), 2, 4, 5, 6, float("inf")],
                                      ["<2", "2–<4", "4–<5", "5–<6", "≥6"]), height=190, color=ORANGE)
        with d:
            st.markdown("**Depth distribution · km**")
            st.bar_chart(distribution(visible.depth_km, [-float("inf"), 0, 70, 300, float("inf")],
                                      ["<0", "0–<70", "70–<300", "≥300"]), height=190, color=GREEN)
    st.subheader("Event catalog")
    query = st.text_input("Search by place or USGS ID", key="catalog_search").strip()
    if query:
        mask = visible.place.str.contains(query, regex=False, case=False) | visible.event_id.str.contains(
            query, regex=False, case=False)
        visible = visible[mask]
    event_table(visible)
    if not visible.empty:
        with st.expander("Open event details from catalog"):
            event_id = st.selectbox("USGS event ID", visible.event_id, key="atlas_event_detail")
            show_event(visible, event_id)


def manage_locations():
    saved = core.locations(DB)
    with st.expander("Manage saved locations", expanded=saved.empty):
        labels = dict(zip(saved.id, saved.name))
        current = st.selectbox("Location to edit", [None, *labels],
                               format_func=lambda value: labels.get(value, "Add a new location"))
        row = None if current is None else saved.loc[saved.id.eq(current)].iloc[0]
        with st.form(f"location_{current}"):
            name = st.text_input("Location name", "" if row is None else row["name"], max_chars=100)
            a, b = st.columns(2)
            latitude = a.number_input("Latitude", -90.0, 90.0,
                                      0.0 if row is None else float(row.latitude), format="%.6f")
            longitude = b.number_input("Longitude", -180.0, 180.0,
                                       0.0 if row is None else float(row.longitude), format="%.6f")
            if st.form_submit_button("Save location", type="primary"):
                try:
                    core.save_location(DB, name, latitude, longitude, current)
                except (ValueError, sqlite3.IntegrityError) as error:
                    st.error(str(error) if isinstance(error, ValueError) else "That name is already in use.")
                else:
                    notice("Location saved.")
        if current is not None and st.button("Remove from active locations", help="Previous reviews stay available."):
            core.archive_location(DB, int(current))
            notice("Location removed from active analysis.")
        if st.button("Add three demo cities", help="Approximate public city centres for demonstrations."):
            all_names = set(core.locations(DB, include_archived=True).name.str.casefold())
            count = 0
            for name, lat, lon in spatial.DEMO_CITIES:
                if name.casefold() not in all_names:
                    core.save_location(DB, name, lat, lon)
                    count += 1
            notice(f"Added {count} demo locations. They use approximate city centres.")
    return saved


def intelligence(frame, as_of):
    hero("Spatial Intelligence", "Compare recent earthquakes near several saved locations. Review membership is based on WGS84 surface distance to the epicenter.")
    saved = manage_locations()
    if saved.empty or as_of is None:
        st.info("Save a location or add demo cities, then refresh the USGS feed to begin.")
        return
    radius = st.number_input("Search radius (km)", 1.0, 20000.0, 250.0, step=25.0)
    visible, _ = filters(frame, as_of, "spatial")
    summary, all_matches = spatial.batch_analysis(visible, saved, radius)
    pairs = [(eid, loc) for loc, events in all_matches.items() for eid in events.event_id]
    ids = dict(zip(saved.id, saved.name))
    chart, panel = st.columns([2.2, 1.25])
    with panel:
        st.subheader("Location comparison")
        loc_id = st.selectbox("Focus location", list(ids), format_func=ids.get)
        st.dataframe(summary, hide_index=True, column_config={
            "location": "Location", "events": "Events",
            "nearest_km": st.column_config.NumberColumn("Nearest (km)", format="%.2f"),
            "max_magnitude": st.column_config.NumberColumn("Max M", format="%.2f"),
        })
        if pairs:
            with st.expander(f"Queue matching pairs · {len(pairs):,}"):
                st.caption("Each event and location pair can appear once. Existing reviews keep their current status.")
                ack = st.checkbox("Confirm queueing all matching pairs")
                if st.button("Queue all matching pairs", disabled=not ack):
                    added, duplicate, skipped = core.queue_batch(DB, pairs, radius)
                    st.success(f"{added:,} added · {duplicate:,} already queued · {skipped:,} no longer eligible")
    loc = saved.loc[saved.id.eq(loc_id)].iloc[0]
    matches = all_matches[int(loc_id)]
    with chart:
        st.subheader("Proximity Map")
        st.pydeck_chart(maps.deck(matches, "Proximity Map", location=loc, radius=radius), height=450,
                        alt="Selected location, WGS84 search perimeter and matching events")
        legend("Proximity Map")
    if radius > 10_000:
        st.caption("Searches above 10,000 km are calculated globally. The perimeter is omitted at this display scale.")
    if abs(loc.latitude) > 84:
        st.caption("The map viewport uses Web Mercator. Polar searches still use full WGS84 coordinates.")
    if matches.empty:
        st.info("This location has no matching events.")
        return
    st.subheader("Nearby events")
    event_table(matches)
    lookup = matches.set_index("event_id")
    selected = st.selectbox("Event to queue", list(lookup.index),
                            format_func=lambda e: f"{e} · {lookup.loc[e, 'place']} · {lookup.loc[e, 'distance_km']:.1f} km")
    if st.button("Add to review queue", type="primary"):
        try:
            added = core.queue_review(DB, selected, int(loc_id), radius)
            st.success("Added as Pending." if added else "This event and location are already queued.")
        except ValueError as exc:
            st.warning(str(exc))


def sync_time(row):
    if row is None:
        return "None recorded"
    legacy = pd.isna(row.completed_at)
    timestamp = row.attempted_at if legacy else row.completed_at
    label = pd.Timestamp(timestamp).strftime("%d %b %Y · %H:%M:%S UTC")
    return f"{label} (legacy attempt time)" if legacy else label


def data_journey(overview, catalog_count, queue_count):
    latest = overview.latest
    as_of = overview.source_snapshot_ms
    status = "No attempts yet" if latest is None else latest.status.title()
    verified = "" if latest is None or pd.isna(latest.verified) else f" · {int(latest.verified):,} verified in SQLite"
    stages = (
        ("USGS API", f"Latest synchronization: {status}"),
        ("Data extraction", "No source response stored" if latest is None else
         f"{int(latest.received):,} received · {str(latest.attempted_at).replace('T', ' ')}"),
        ("Validation & cleaning", "No records validated" if latest is None else
         f"{int(latest.received - latest.rejected - latest.duplicates):,} valid unique · "
         f"{int(latest.rejected):,} rejected · {int(latest.duplicates):,} duplicate{verified}"),
        ("SQLite database", f"{catalog_count:,} events stored"),
        ("Spatial analysis", f"{len(core.locations(DB)):,} active locations · WGS84"),
        ("Review & reporting", f"{queue_count:,} tracked pairs · CSV export"),
    )
    markup = "".join(f'<div class="qw-stage"><span>{i:02d}</span><b>{html.escape(title)}</b>'
                     f'<p>{html.escape(value)}</p></div>' for i, (title, value) in enumerate(stages, 1))
    st.html(f'<section class="qw-journey" aria-label="Actual data journey">{markup}</section>')
    complete, effective = st.columns(2)
    complete.caption(f"Latest complete synchronization · {sync_time(overview.complete)}")
    effective_status = "" if overview.effective is None else f" · {overview.effective.status.title()}"
    effective.caption(f"Latest effective data synchronization · {sync_time(overview.effective)}{effective_status}")
    if as_of is not None:
        st.caption(f"Latest usable source snapshot · {utc_label(as_of)}")


def review_workspace(report):
    if report.empty:
        st.info("Queue a match from Spatial Intelligence to begin.")
        return
    cols = st.columns(4)
    for box, (label, options) in zip(cols, (
        ("Pending", ["Pending"]), ("In review", ["In review"]),
        ("Resolved", ["Resolved"]), ("Needs recheck", ["Needs recheck"]),
    )):
        box.metric(label, int(report.queue_status.isin(options).sum()))
    f, s = st.columns([1, 2])
    status = f.selectbox("Review status", QUEUE)
    search = s.text_input("Search task, location, event or notes").strip()
    visible = report if status == "All" else report[report.queue_status.eq(status)]
    if search:
        mask = visible[["event_id", "location_name", "place", "notes"]].apply(
            lambda c: c.str.contains(search, case=False, regex=False)).any(axis=1)
        visible = visible[mask]
    st.download_button("Download review CSV", core.report_csv(visible), "quakewatch-reviews.csv",
                       "text/csv", disabled=visible.empty)
    if visible.empty:
        st.info("No reviews match these filters.")
        return
    cols = ["queue_status", "event_id", "location_name", "distance_km", "radius_km",
            "within_radius_at_analysis", "updated_at", "detail_url"]
    overview = visible[cols].assign(within_radius_at_analysis=visible.within_radius_at_analysis.astype(bool),
                                    updated_at=pd.to_datetime(visible.updated_at, format="ISO8601", utc=True))
    st.dataframe(overview, hide_index=True, column_config={
        "queue_status": "Queue status", "event_id": "USGS event", "location_name": "Location",
        "distance_km": st.column_config.NumberColumn("Distance (km)", format="%.2f"),
        "radius_km": "Radius (km)", "within_radius_at_analysis": "Within radius",
        "updated_at": st.column_config.DatetimeColumn("Updated (UTC)", format="YYYY-MM-DD HH:mm"),
        "detail_url": st.column_config.LinkColumn("Source", display_text="USGS ↗"),
    })
    row_idx = st.selectbox("Review to edit", list(visible.index),
                           format_func=lambda i: f"{visible.loc[i, 'event_id']} · {visible.loc[i, 'location_name']}")
    row = visible.loc[row_idx]
    eid, lid = row.event_id, int(row.location_id)
    if row.queue_status == "Needs recheck":
        reasons = []
        if row.source_changed:
            reasons.append("USGS revised the event")
        if row.location_moved:
            reasons.append("the location coordinates changed")
        st.warning("Recheck required: " + " and ".join(reasons) + ".")
        if st.button("Recalculate review basis"):
            core.recheck_review(DB, eid, lid)
            notice("Basis recalculated. The task is now Pending, and its previous basis is in the history.")
    if row.location_archived:
        st.caption("This location is archived. Prior review records remain available.")
    with st.form(f"review_{eid}_{lid}"):
        choices = core.STATUSES if row.queue_status != "Needs recheck" else core.STATUSES[:2]
        new_status = st.selectbox("New status", choices, index=choices.index(row.status) if row.status in choices else 0)
        notes = st.text_area("Review notes", row.notes, max_chars=2000)
        if st.form_submit_button("Save review", type="primary"):
            try:
                core.update_review(DB, eid, lid, new_status, notes)
            except ValueError as exc:
                st.warning(str(exc))
            else:
                notice("Review saved.")
    with st.expander("Analysis basis and task history"):
        st.caption(f"Created {row.created_at} · Basis revision {utc_label(row.event_updated_ms)} · "
                   f"Latest USGS revision {utc_label(row.latest_event_updated_ms)}")
        st.caption(f"Recorded point {row.location_latitude:.5f}°, {row.location_longitude:.5f}° · "
                   f"Distance {row.distance_km:.2f} km · Radius {row.radius_km:.1f} km")
        st.dataframe(core.review_actions(DB, eid, lid), hide_index=True)


def operations(history, overview, catalog_count):
    hero("Review & Data Operations", "Triage spatial matches, record decisions, and follow each result back to its source refresh.")
    report = core.review_report(DB)
    st.subheader("Data Journey")
    data_journey(overview, catalog_count, len(report))
    tasks, sync = st.tabs(["Review queue", "Sync history"])
    with tasks:
        review_workspace(report)
    with sync:
        st.markdown(f"[USGS all-month GeoJSON source]({core.FEED_URL})")
        if history.empty:
            st.info("No refresh attempts recorded.")
        else:
            status = st.selectbox("Refresh outcome", ["All", "success", "partial", "failed"])
            view = history.copy() if status == "All" else history[history.status.eq(status)].copy()
            view["generated_utc"] = utc(view.pop("generated_ms"))
            st.dataframe(view, hide_index=True, column_config={
                "attempted_at": "Attempted (UTC)", "completed_at": "Completed (UTC)",
                "verified": "Verified stored versions", "message": "Errors and validation details",
                "source_url": st.column_config.LinkColumn("Source", display_text="USGS ↗"),
            })


def main():
    st.set_page_config(page_title="QuakeWatch · Modern Seismic Atlas", page_icon="🌐", layout="wide")
    core.initialize(DB)
    masthead()
    main_nav, sync = st.columns([4.8, 1.2], vertical_alignment="center")
    page = main_nav.radio("Workspace", PAGES, horizontal=True, label_visibility="collapsed")
    if sync.button("Refresh USGS feed", type="primary", width="stretch"):
        with st.spinner("Reading and validating the USGS feed…"):
            outcome = core.refresh(DB)
        if outcome.status == "success":
            st.success(f"Complete synchronization · {outcome.received:,} received · "
                       f"{outcome.changed:,} changed · {outcome.verified:,} verified in SQLite")
    history = core.runs(DB)
    overview = core.sync_overview(history)
    as_of = overview.source_snapshot_ms
    latest = overview.latest
    if latest is not None and latest.status == "partial":
        count = latest.changed if pd.isna(latest.verified) else latest.verified
        st.warning(f"Partial synchronization · {int(latest.rejected):,} rejected · "
                   f"{int(count):,} confirmed in SQLite. See Sync history for validation details.")
    elif latest is not None and latest.status == "failed":
        st.error("Synchronization failed. Previously stored data remains available if present. "
                 "See Sync history for details.")
    if as_of is not None:
        detail = f"Source snapshot · {utc_label(as_of)}"
        if pd.Timestamp.now(tz="UTC").timestamp() * 1000 - as_of > 24 * spatial.HOUR_MS:
            detail += " · More than 24 hours old"
        st.caption(detail)
    if message := st.session_state.pop("qw_message", None):
        st.success(message)
    if page == PAGES[2]:
        count = int(core.table(DB, "SELECT count(*) AS n FROM earthquakes").iloc[0].n)
        operations(history, overview, count)
    elif page == PAGES[0]:
        atlas(core.events(DB), as_of, history)
    else:
        intelligence(core.events(DB), as_of)


if __name__ == "__main__":
    main()
