from __future__ import annotations

import unittest

from climbcompare import cli, normalize, registry
from climbcompare.collectors import eight_a
from climbcompare.db import Database
from climbcompare.http import HttpError

from tests.helpers import NOW, FakeFetcher

URL = f"{eight_a.BASE}/bouldering/united-states/horse-pens-40/ascents"
HP40 = [c for c in registry.load_registry() if c.slug == "horse-pens-40"]


def item(ascent_id, day, **extra):
    base = {
        "ascentId": ascent_id,
        "date": f"{day}T12:00:00+00:00",
        "userName": "Some Climber",
        "userSlug": "some-climber",
        "comment": "private words",
        "difficulty": "7A",
        "gradeIndex": 23,
        "type": "rp",
        "tries": 2,
        "sectorSlug": "middle-area",
        "zlaggableSlug": "supa-coola",
        "project": False,
        "duplicate": False,
    }
    return {**base, **extra}


def pages(*page_items):
    def route(params):
        index = params["pageIndex"]
        return {
            "items": page_items[index],
            "pagination": {"pageIndex": index, "hasNext": index + 1 < len(page_items)},
        }

    return route


class EightATest(unittest.TestCase):
    def test_stores_recent_sends_without_user_data(self):
        db = Database(":memory:")
        fetcher = FakeFetcher({URL: pages([item(1, "2026-12-13"), item(2, "2026-12-12", project=True), item(3, "2026-12-12", duplicate=True)])})
        result = eight_a.collect(db, fetcher, HP40, NOW, headers={"Authorization": "Bearer x"})
        self.assertEqual(result.saved, 1)
        rows = db.conn.execute("SELECT * FROM ascents").fetchall()
        self.assertEqual([r["day"] for r in rows], ["2026-12-13"])
        self.assertEqual(rows[0]["grade_index"], 23)
        self.assertNotIn("Some Climber", " ".join(str(v) for v in tuple(rows[0])))
        self.assertEqual(set(rows[0].keys()) & {"user_name", "user_slug", "comment"}, set())
        self.assertEqual(fetcher.calls[0][2], {"Authorization": "Bearer x"})

    def test_stops_at_cutoff_and_rerun_adds_nothing(self):
        db = Database(":memory:")
        fetcher = FakeFetcher(
            {URL: pages([item(1, "2026-12-13"), item(2, "2026-12-01")], [item(3, "2026-11-20")], [item(4, "2026-11-10")])}
        )
        first = eight_a.collect(db, fetcher, HP40, NOW, since_days=14)
        self.assertEqual(first.saved, 2)  # 2026-11-30 is the cutoff
        self.assertEqual(len(fetcher.calls), 2)  # page 2 is entirely older, page 3 is never requested
        again = eight_a.collect(db, fetcher, HP40, NOW, since_days=14)
        self.assertEqual(again.saved, 0)

    def test_crag_without_path_is_skipped(self):
        db = Database(":memory:")
        unmapped = [c for c in registry.load_registry() if c.slug == "frankenjura"]
        result = eight_a.collect(db, FakeFetcher(), unmapped, NOW)
        self.assertEqual((result.saved, result.skipped), (0, 1))

    def test_refused_credentials_raise_auth_error(self):
        db = Database(":memory:")
        fetcher = FakeFetcher({URL: HttpError(401, "login required", {})})
        with self.assertRaises(eight_a.AuthError):
            eight_a.collect(db, fetcher, HP40, NOW)

    def test_other_http_errors_are_reported(self):
        db = Database(":memory:")
        fetcher = FakeFetcher({URL: HttpError(500, "boom", {})})
        result = eight_a.collect(db, fetcher, HP40, NOW)
        self.assertEqual((result.saved, len(result.errors)), (0, 1))

    def test_page_limit_is_noted(self):
        db = Database(":memory:")
        fetcher = FakeFetcher({URL: pages([item(1, "2026-12-13")], [item(2, "2026-12-13")], [item(3, "2026-12-13")])})
        result = eight_a.collect(db, fetcher, HP40, NOW, max_pages=2)
        self.assertEqual(result.saved, 2)
        self.assertEqual(len(result.notes), 1)

    def test_auth_headers_come_from_environment_only(self):
        self.assertEqual(eight_a.auth_headers({}), {})
        env = {"EIGHT_A_AUTHORIZATION": "Bearer t", "EIGHT_A_COOKIE": "a=b"}
        self.assertEqual(eight_a.auth_headers(env), {"Authorization": "Bearer t", "Cookie": "a=b"})


CONDITIONS_URL = f"{eight_a.BASE}/bouldering/united-states/horse-pens-40/conditions"
CONDITIONS = {
    "state": "locked",
    "hourly": {
        "series": [
            {"at": "2026-12-15T14:00", "rock": "dry", "score": 73},
            {"at": "2026-12-15T15:00", "rock": "wet", "score": 30},
            {"at": "2026-12-15T16:00", "rock": "something-new", "score": 50},
            {"at": "2026-12-15T17:00", "rock": "damp"},
        ]
    },
}


class EightAMappingTest(unittest.TestCase):
    def setUp(self):
        self.crags = {c.slug: c for c in registry.load_registry()}

    def test_area_crags_use_the_areas_endpoint_for_ascents(self):
        bishop = self.crags["bishop"]
        self.assertEqual(eight_a.ascents_url(bishop), f"{eight_a.ROOT}/areas/united-states/bishop-ca/ascents")
        self.assertEqual(f"{eight_a.BASE}/{bishop.eight_a}/conditions", f"{eight_a.BASE}/bouldering/united-states/buttermilks/conditions")
        self.assertEqual(eight_a.ascents_url(self.crags["rocktown"]), f"{eight_a.BASE}/bouldering/united-states/rocktown/ascents")

    def test_fontainebleau_crags_share_one_request(self):
        fonty = [c for c in self.crags.values() if c.slug.startswith("fontainebleau")]
        self.assertEqual(len(fonty), 4)
        url = f"{eight_a.BASE}/bouldering/france/fontainebleau"
        fetcher = FakeFetcher({f"{url}/conditions": CONDITIONS, f"{url}/ascents": pages([item(1, "2026-12-13")])})
        db = Database(":memory:")
        cond = eight_a.collect_conditions(db, fetcher, fonty, NOW)
        self.assertEqual((cond.saved, len(fetcher.calls)), (4, 1))
        asc = eight_a.collect(db, fetcher, fonty, NOW)
        self.assertEqual((asc.saved, len(fetcher.calls)), (1, 2))

    def test_only_unmapped_crags_remain(self):
        self.assertEqual(sorted(s for s, c in self.crags.items() if not c.eight_a), ["frankenjura"])


class EightAConditionsTest(unittest.TestCase):
    def test_conditions_are_stored_and_adapted_to_utc_hours(self):
        db = Database(":memory:")
        fetcher = FakeFetcher({CONDITIONS_URL: CONDITIONS})
        result = eight_a.collect_conditions(db, fetcher, HP40, NOW, {"Cookie": "a=b"})
        self.assertEqual(result.saved, 1)
        self.assertEqual(len(result.notes), 1)  # 'locked'
        self.assertEqual(fetcher.calls[0][2], {"Cookie": "a=b"})

        readings = normalize.load_readings(db, HP40)
        mine = [r for r in readings if r.source == "eight_a"]
        self.assertEqual([(r.hour.hour, r.state, r.score) for r in mine], [(20, "dry", 3.65), (21, "wet", 1.5), (23, "damp", None)])

    def test_refused_credentials_raise_auth_error(self):
        fetcher = FakeFetcher({CONDITIONS_URL: HttpError(403, "forbidden", {})})
        with self.assertRaises(eight_a.AuthError):
            eight_a.collect_conditions(Database(":memory:"), fetcher, HP40, NOW)

    def test_source_is_opt_in(self):
        args = cli.build_parser().parse_args(["snapshot"])
        self.assertNotIn("eight_a", args.source)
        args = cli.build_parser().parse_args(["snapshot", "--source", "eight_a"])
        self.assertEqual(args.source, ["eight_a"])


if __name__ == "__main__":
    unittest.main()
