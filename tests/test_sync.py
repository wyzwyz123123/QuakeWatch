import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.error import URLError
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from quakewatch import core
from test_core import fixture_event, fixture_feed


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "catalog.sqlite"
        core.initialize(self.path)

    def refresh(self, *events, generated=1_760_000_005_000):
        payload = json.loads(fixture_feed(*events))
        payload["metadata"]["generated"] = generated
        return core.refresh(self.path, lambda _: json.dumps(payload))

    def overview(self):
        return core.sync_overview(core.runs(self.path))

    def test_partial_first_sync_displays_warning_and_effective_time(self):
        outcome = self.refresh(fixture_event(), {"type": "Feature"})
        self.assertEqual((outcome.status, outcome.rejected, outcome.verified), ("partial", 1, 1))
        summary = self.overview()
        self.assertIsNone(summary.complete)
        self.assertEqual(summary.effective.status, "partial")
        self.assertIsNotNone(summary.effective.completed_at)
        with patch.dict(os.environ, {"QUAKEWATCH_DB": str(self.path)}):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
            app.radio[0].set_value("Review & Data Operations").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Partial synchronization" in w.value for w in app.warning))
        captions = [item.value for item in app.caption]
        self.assertIn("Latest complete synchronization · None recorded", captions)
        effective = next(value for value in captions if value.startswith("Latest effective data synchronization"))
        self.assertTrue(effective.endswith("UTC · Partial"), effective)
        self.assertFalse(any("Complete synchronization" in s.value for s in app.success))

    def test_failure_does_not_hide_latest_complete_or_effective_times(self):
        self.refresh(fixture_event())
        self.refresh(fixture_event("second"), {}, generated=1_760_000_010_000)

        def offline(_):
            raise URLError("test connectivity failure")

        self.assertEqual(core.refresh(self.path, offline).status, "failed")
        overview = self.overview()
        self.assertEqual((overview.latest.status, overview.complete.status, overview.effective.status),
                         ("failed", "success", "partial"))
        self.assertEqual(overview.source_snapshot_ms, 1_760_000_010_000)
        self.assertEqual(len(core.events(self.path)), 2)

    def test_stale_only_partial_and_empty_success_do_not_advance_data_sync(self):
        self.refresh(fixture_event(revision=1_760_000_002_000))
        stale = self.refresh(fixture_event(), {}, generated=1_760_000_020_000)
        self.assertEqual((stale.status, stale.changed, stale.verified), ("partial", 0, 0))
        self.assertEqual(self.overview().source_snapshot_ms, 1_760_000_005_000)
        empty = self.refresh(generated=1_760_000_030_000)
        self.assertEqual((empty.status, empty.verified), ("success", 0))
        summary = self.overview()
        self.assertEqual(summary.complete.id, 3)
        self.assertEqual(summary.effective.id, 1)
        self.assertEqual(summary.source_snapshot_ms, 1_760_000_005_000)

    def test_unchanged_revision_counts_only_after_sqlite_verification(self):
        event = fixture_event()
        self.refresh(event)
        repeat = self.refresh(event, event, {}, generated=1_760_000_010_000)
        self.assertEqual((repeat.status, repeat.changed, repeat.duplicates, repeat.verified),
                         ("partial", 0, 1, 1))
        self.assertEqual(self.overview().effective.id, 2)
        self.assertEqual(self.overview().complete.id, 1)

    def test_legacy_migration_keeps_history_and_uses_proven_changes_only(self):
        old = self.path.with_name("v20.sqlite")
        with core.database(old) as conn:
            conn.executescript(core.SCHEMA.replace(", verified INTEGER, completed_at TEXT", ""))
            for status, changed in (("partial", 2), ("success", 0)):
                conn.execute("""INSERT INTO ingest_runs(source_url,attempted_at,generated_ms,status,changed)
                                VALUES (?, '2026-01-01T00:00:00+00:00', 1000, ?, ?)""",
                             (core.FEED_URL, status, changed))
        core.initialize(old)
        core.initialize(old)
        overview = core.sync_overview(core.runs(old))
        self.assertEqual(overview.complete.id, 2)
        self.assertEqual(overview.effective.id, 1)
        self.assertIsNone(overview.effective.completed_at)
