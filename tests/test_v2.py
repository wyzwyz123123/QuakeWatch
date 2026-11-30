import tempfile
import unittest
from pathlib import Path

import pandas as pd

from quakewatch import core, spatial
from test_core import fixture_event, fixture_feed


class AtlasTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "atlas.sqlite"
        core.initialize(self.path)
        self.sync(fixture_event())

    def sync(self, *events):
        return core.refresh(self.path, lambda _: fixture_feed(*events))

    def test_exact_search_boundary_and_dateline_path(self):
        _, _, metres = core.GEOD.inv(-179.9, 0, 179.9, 0)
        radius = metres / 1000
        frame = core.events(self.path)
        self.assertEqual(len(core.nearby(frame, 0, -179.9, radius)), 1)
        self.assertTrue(core.nearby(frame, 0, -179.9, radius - 1e-6).empty)
        paths = spatial.boundary_paths(0, 179.9, 25)
        self.assertGreater(len(paths), 1)
        for line in paths:
            for a, b in zip(line, line[1:]):
                self.assertLessEqual(abs(a[0] - b[0]), 180)
            for lon, lat in line:
                if abs(lon) < 180:
                    self.assertAlmostEqual(core.GEOD.inv(179.9, 0, lon, lat)[2] / 1000, 25, places=8)

    def test_batch_matching_and_idempotent_queue(self):
        east = core.save_location(self.path, "East", 0, 179.9)
        west = core.save_location(self.path, "West", 0, -179.9)
        core.save_location(self.path, "Distant", 45, 45)
        scope, matches = spatial.batch_analysis(core.events(self.path), core.locations(self.path), 25)
        self.assertEqual(dict(zip(scope.location, scope.events)), {"East": 1, "West": 1, "Distant": 0})
        pairs = [(event_id, loc) for loc, rows in matches.items() for event_id in rows.event_id]
        self.assertEqual(core.queue_batch(self.path, pairs, 25), (2, 0, 0))
        self.assertEqual(core.queue_batch(self.path, pairs, 25), (0, 2, 0))
        self.assertEqual(set(core.review_report(self.path).location_id), {east, west})

    def test_upstream_revision_requires_recheck_and_keeps_notes(self):
        loc = core.save_location(self.path, "Station", 0, 179.9)
        core.queue_review(self.path, "fixture1", loc, 25)
        core.update_review(self.path, "fixture1", loc, "Resolved", "Reviewed")
        newest = fixture_event(revision=1_760_000_003_000)
        newest["geometry"]["coordinates"][0] = 179.8
        self.sync(newest)
        prior = core.review_report(self.path).iloc[0]
        self.assertTrue(prior.source_changed)
        self.assertEqual(prior.queue_status, "Needs recheck")
        self.assertEqual(prior.status, "Resolved")
        core.recheck_review(self.path, "fixture1", loc)
        latest = core.review_report(self.path).iloc[0]
        self.assertEqual(latest.status, "Pending")
        self.assertEqual(latest.notes, "Reviewed")
        self.assertAlmostEqual(latest.distance_km, 11.1319, places=3)
        self.assertFalse(latest.source_changed)
        self.assertIn("Needs recheck", core.report_csv(pd.DataFrame([prior])).decode("utf-8-sig"))

    def test_density_conservation_and_pacific_wrap(self):
        frame = pd.concat(
            [core.events(self.path).assign(longitude=x, latitude=y)
             for x, y in [(179.9, 0), (-179.9, 0), (0, 0), (180, -90), (-180, 90)]],
            ignore_index=True,
        )
        self.assertEqual(sum(c["count"] for c in spatial.density_cells(frame)), len(frame))
        pacific = spatial.filter_events(frame, 1_760_000_005_000, 24, 0, -10, 10, "Pacific")
        self.assertEqual(list(pacific.longitude), [179.9, -179.9])
        self.assertTrue(spatial.filter_events(frame, 1_760_000_005_000, 24, 0, 0, 10).empty)
