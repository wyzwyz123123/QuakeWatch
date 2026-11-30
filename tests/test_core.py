import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import URLError

import pandas as pd

from quakewatch import core


def fixture_event(event_id="fixture1", revision=1_760_000_001_000, mag=4.0):
    return {
        "type": "Feature", "id": event_id,
        "geometry": {"type": "Point", "coordinates": [179.9, 0, -1]},
        "properties": {"mag": mag, "place": "Fixture", "type": "earthquake",
                       "time": 1_760_000_000_000, "updated": revision},
    }


def fixture_feed(*features):
    return json.dumps({"type": "FeatureCollection", "features": features,
                       "metadata": {"generated": 1_760_000_005_000, "count": len(features), "status": 200}})


class CoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.sqlite"
        core.initialize(self.db)

    def refresh(self, *features):
        return core.refresh(self.db, lambda _: fixture_feed(*features))

    def test_wgs84_equator_and_dateline(self):
        frame = pd.DataFrame({"longitude": [1.0, 179.9, -179.9], "latitude": [0.0] * 3})
        self.assertAlmostEqual(core.nearby(frame, 0, 0, 112).iloc[0].distance_km, 111.31949, places=4)
        result = core.nearby(frame, 0, 179.9, 23)
        self.assertEqual(len(result), 2)
        self.assertAlmostEqual(result.iloc[1].distance_km, 22.2639, places=3)
        self.assertEqual(len(core.nearby(frame, 0, 179.9, 0)), 1)
        self.assertTrue(core.nearby(frame.iloc[:0], 0, 0, 10).empty)

    def test_duplicate_and_update_with_no_regression(self):
        old, new = fixture_event(), fixture_event(revision=1_760_000_002_000, mag=5)
        result = self.refresh(new, old)
        self.assertEqual((result.received, result.changed, result.duplicates), (2, 1, 1))
        self.assertEqual(self.refresh(old).changed, 0)
        self.assertEqual(self.refresh(new).changed, 0)
        newest = fixture_event(revision=1_760_000_003_000, mag=6.0)
        self.assertEqual(self.refresh(newest).changed, 1)
        row = core.events(self.db).iloc[0]
        self.assertEqual((row.magnitude, row.source_url), (6.0, core.FEED_URL))
        self.assertEqual(int(row.ingest_run_id), int(core.runs(self.db).iloc[0].id))

    def test_optional_and_required_fields(self):
        good = fixture_event(mag=None)
        good["geometry"]["coordinates"].pop()
        bad = fixture_event("invalid")
        del bad["properties"]["updated"]
        result = self.refresh(good, bad)
        self.assertEqual((result.status, result.changed, result.rejected), ("partial", 1, 1))
        self.assertTrue(pd.isna(core.events(self.db).iloc[0].magnitude))
        self.assertTrue(pd.isna(core.events(self.db).iloc[0].depth_km))
        self.assertEqual(self.refresh(bad).status, "failed")
        self.assertEqual(len(core.events(self.db)), 1)

    def test_api_and_corrupt_document_fail_safely(self):
        self.refresh(fixture_event())

        def fail(_):
            raise URLError("test network failure")

        self.assertEqual(core.refresh(self.db, fail).status, "failed")
        for body in ("<html>error</html>", '{"type":"FeatureCollection","features":[]}'):
            self.assertEqual(core.refresh(self.db, lambda _: body).status, "failed")
        self.assertEqual(len(core.events(self.db)), 1)
        self.assertEqual(list(core.runs(self.db).status), ["failed", "failed", "failed", "success"])

    def test_review_reports_and_location_lifecycle(self):
        self.refresh(fixture_event())
        loc = core.save_location(self.db, "Dateline", 0, -179.9)
        saved = core.locations(self.db).iloc[0]
        self.assertEqual(len(core.nearby(core.events(self.db), saved.latitude, saved.longitude, 30)), 1)
        with self.assertRaises(ValueError):
            core.queue_review(self.db, "fixture1", loc, 1)
        self.assertTrue(core.queue_review(self.db, "fixture1", loc, 30))
        self.assertFalse(core.queue_review(self.db, "fixture1", loc, 30))
        core.save_location(self.db, "Renamed", 1, -179.9, loc)
        self.assertEqual(core.review_report(self.db).iloc[0].queue_status, "Needs recheck")
        with self.assertRaises(ValueError):
            core.update_review(self.db, "fixture1", loc, "Resolved", "")
        core.recheck_review(self.db, "fixture1", loc)
        self.assertTrue(core.update_review(self.db, "fixture1", loc, "Resolved", "=2+2"))
        core.archive_location(self.db, loc)
        self.assertTrue(core.locations(self.db).empty)
        report = core.review_report(self.db)
        self.assertEqual(report.iloc[0].status, "Resolved")
        self.assertEqual(report.iloc[0].location_latitude, 1)
        self.assertFalse(report.iloc[0].within_radius_at_analysis)
        self.assertEqual(len(core.review_actions(self.db, "fixture1", loc)), 4)
        csv = core.report_csv(report).decode("utf-8-sig")
        self.assertIn("'=2+2", csv)
        self.assertIn("occurred_utc", csv)


if __name__ == "__main__":
    unittest.main()
