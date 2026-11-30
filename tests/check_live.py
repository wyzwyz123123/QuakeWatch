"""Exercise Streamlit with the actual USGS feed and an isolated SQLite DB."""

import argparse
import csv
import io
import os
import tempfile
from time import perf_counter
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from quakewatch import core


def widget(app, kind, label):
    return next(item for item in getattr(app, kind) if item.label == label)


def clean(app):
    if app.exception:
        raise AssertionError(app.exception[0].message)


def check(snapshot=None):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "acceptance.sqlite"
        with patch.dict(os.environ, {"QUAKEWATCH_DB": str(db)}):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=50).run()
            clean(app)
            start = perf_counter()
            if snapshot:
                real_payload = snapshot.read_bytes()
                result = core.refresh(db, lambda _: real_payload)
                if result.status != "success":
                    raise AssertionError(result)
                app.run()
            else:
                widget(app, "button", "Refresh USGS feed").click().run()
            refresh_seconds = perf_counter() - start
            clean(app)
            history = core.runs(db)
            assert history.iloc[0].status == "success", history.iloc[0].message
            frame = core.events(db)
            assert not frame.empty and frame.event_id.is_unique
            assert app.get("deck_gl_json_chart"), "Monitor map missing"
            widget(app, "radio", "Map view").set_value("Density Map").run()
            clean(app)
            assert app.get("deck_gl_json_chart"), "Density map missing"
            widget(app, "radio", "Map view").set_value("Event Map").run()
            widget(app, "checkbox", "Include unknown magnitude or depth").set_value(False).run()
            widget(app, "number_input", "Minimum magnitude").set_value(12.0).run()
            assert widget(app, "metric", "Matching events").value == "0"
            selected = frame.loc[frame.event_type.eq("earthquake") & frame.magnitude.ge(0)].iloc[0]
            widget(app, "radio", "Workspace").set_value("Spatial Intelligence").run()
            widget(app, "text_input", "Location name").set_value("Acceptance location")
            widget(app, "number_input", "Latitude").set_value(float(selected.latitude))
            widget(app, "number_input", "Longitude").set_value(float(selected.longitude))
            widget(app, "button", "Save location").click().run()
            clean(app)
            assert len(core.locations(db)) == 1
            widget(app, "number_input", "Search radius (km)").set_value(25.0).run()
            clean(app)
            widget(app, "selectbox", "Event to queue").set_value(selected.event_id).run()
            widget(app, "button", "Add to review queue").click().run()
            clean(app)
            widget(app, "radio", "Workspace").set_value("Review & Data Operations").run()
            clean(app)
            widget(app, "selectbox", "New status").set_value("Resolved")
            widget(app, "text_area", "Review notes").set_value("Real-feed workflow check")
            widget(app, "button", "Save review").click().run()
            clean(app)
            widget(app, "selectbox", "Review status").set_value("Resolved").run()
            assert app.get("download_button") and not app.get("download_button")[0].proto.disabled
            rows = list(csv.DictReader(io.StringIO(core.report_csv(core.review_report(db)).decode("utf-8-sig"))))
            assert len(rows) == 1 and rows[0]["status"] == "Resolved"
            assert rows[0]["event_id"] == selected.event_id and rows[0]["source_url"] == core.FEED_URL
            assert rows[0]["notes"] == "Real-feed workflow check" and rows[0]["occurred_utc"].endswith("Z")
            assert float(rows[0]["distance_km"]) < 0.001
            print(f"PASS | features={len(frame)} | earthquake={sum(frame.event_type.eq('earthquake'))} "
                  f"| reviewed={selected.event_id} | csv_rows={len(rows)} | refresh_through_render_s={refresh_seconds:.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, help="Optional real USGS file for offline replay")
    check(parser.parse_args().snapshot)
