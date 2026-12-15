from __future__ import annotations

import unittest

from climbcompare import registry
from climbcompare.collectors import beta_rocks, blocweather, climbingweather, climbit, condicaster
from climbcompare.db import Database
from climbcompare.http import HttpError

from tests.helpers import NOW, FakeFetcher


def crags(*slugs):
    return registry.select(registry.load_registry(), list(slugs))


class RegistryTest(unittest.TestCase):
    def test_registry_is_consistent(self):
        loaded = registry.load_registry()
        self.assertEqual(len(loaded), 25)
        self.assertEqual({c.group for c in loaded}, set(registry.GROUPS))
        paths = [c.blocweather for c in loaded]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertTrue(all(c.blocweather for c in loaded))

    def test_select_rejects_unknown(self):
        with self.assertRaises(ValueError):
            registry.select(registry.load_registry(), ["nowhere"])

    def test_select_by_group(self):
        us = registry.select(registry.load_registry(), groups=["us"])
        self.assertEqual({c.country for c in us}, {"US"})


class BlocWeatherTest(unittest.TestCase):
    def test_collect_stores_both_kinds_and_caches_spot_id(self):
        db = Database(":memory:")
        base = blocweather.BASE
        fetcher = FakeFetcher(
            {
                f"{base}/data/germany/nordrhein-westfalen/nideggen": {"id": "spot-1"},
                f"{base}/spots/spot-1/conditions": [{"timestamp": "x"}],
                f"{base}/spots/spot-1/weather": [{"timestamp": "x"}],
            }
        )
        result = blocweather.collect(db, fetcher, crags("nideggen"), NOW)
        self.assertEqual(result.saved, 2)
        self.assertEqual(db.get_service_id("nideggen", "blocweather"), "spot-1")
        _, params, _ = fetcher.calls[1]
        self.assertEqual(params["start"], "2026-12-12T11:00:00.000Z")
        self.assertEqual(params["end"], "2026-12-28T11:00:00.000Z")

        blocweather.collect(db, fetcher, crags("nideggen"), NOW)
        lookups = [c for c in fetcher.calls if c[0].endswith("/data/germany/nordrhein-westfalen/nideggen")]
        self.assertEqual(len(lookups), 1)

    def test_http_error_is_reported_not_raised(self):
        db = Database(":memory:")
        fetcher = FakeFetcher({f"{blocweather.BASE}/data/germany/nordrhein-westfalen/nideggen": HttpError(500, "boom", {})})
        result = blocweather.collect(db, fetcher, crags("nideggen"), NOW)
        self.assertEqual(result.saved, 0)
        self.assertEqual(len(result.errors), 1)


class BetaRocksTest(unittest.TestCase):
    def test_shared_crag_is_fetched_once_and_stored_per_crag(self):
        db = Database(":memory:")
        base = beta_rocks.BASE
        fetcher = FakeFetcher(
            {
                f"{base}/crags/fontainebleau-parent/conditions": {"data": {"label": "good"}},
                f"{base}/crags/fontainebleau-parent/reports": {"data": [], "total": 0},
            }
        )
        result = beta_rocks.collect(db, fetcher, crags("fontainebleau-avon", "fontainebleau-bas-cuvier", "nideggen"), NOW)
        self.assertEqual(len(fetcher.calls), 2)
        self.assertEqual(result.saved, 4)
        self.assertEqual(result.skipped, 1)  # nideggen is not on beta.rocks


class ClimbingWeatherTest(unittest.TestCase):
    def test_only_us_crags_with_an_area_id_are_fetched(self):
        db = Database(":memory:")
        fetcher = FakeFetcher({f"{climbingweather.BASE}/area/detail/785": {"areaId": 785}})
        result = climbingweather.collect(db, fetcher, crags("rocktown", "nideggen"), NOW)
        self.assertEqual((result.saved, result.skipped), (1, 1))
        self.assertEqual(fetcher.calls[0][1], {"days": 7})

    def test_all_us_crags_have_an_area_id_and_no_others_do(self):
        for crag in registry.load_registry():
            self.assertEqual(crag.climbingweather is not None, crag.group == "us", crag.slug)


class ClimbitTest(unittest.TestCase):
    def test_resolve_then_collect_only_for_us_crags(self):
        db = Database(":memory:")
        lookup = {"data": {"areaByLatLong": {"id": "abc", "name": "Orb, The", "path": "USA,Georgia,Rocktown,Orb, The"}}}
        forecast = {"data": {"area": {"id": "abc", "forecasts": {"hourlyForecast": []}}}}
        responses = iter([lookup, forecast])
        fetcher = FakeFetcher({climbit.URL: lambda payload: next(responses)})
        selected = crags("rocktown", "nideggen")

        resolved = climbit.resolve(db, fetcher, selected, NOW)
        self.assertEqual((resolved.saved, resolved.skipped), (1, 1))
        self.assertEqual(db.get_service_id("rocktown", "climbit"), "abc")

        collected = climbit.collect(db, fetcher, selected, NOW)
        self.assertEqual((collected.saved, collected.skipped), (1, 1))
        self.assertEqual(fetcher.calls[1][1]["variables"], {"id": "abc"})

    def test_graphql_errors_are_reported(self):
        db = Database(":memory:")
        db.set_service_id("rocktown", "climbit", "abc")
        fetcher = FakeFetcher({climbit.URL: {"errors": [{"message": "nope"}], "data": None}})
        result = climbit.collect(db, fetcher, crags("rocktown"), NOW)
        self.assertEqual((result.saved, len(result.errors)), (0, 1))

    def test_collect_without_area_id_is_skipped(self):
        db = Database(":memory:")
        result = climbit.collect(db, FakeFetcher(), crags("rocktown"), NOW)
        self.assertEqual((result.saved, result.skipped), (0, 1))


class CondiCasterTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.base = condicaster.BASE

    def conditions_routes(self, *ids):
        return {f"{self.base}/crags/{i}/conditions": {"crag_id": i, "data": []} for i in ids}

    def test_collect_uses_crag_local_date(self):
        fetcher = FakeFetcher(self.conditions_routes(1000044430))
        result = condicaster.collect(self.db, fetcher, crags("magic-wood"), "key", NOW, lead_days=(0, 1))
        self.assertEqual(result.saved, 2)
        self.assertEqual([c[1]["date"] for c in fetcher.calls], ["2026-12-14", "2026-12-15"])
        self.assertEqual(fetcher.calls[0][2], {"Authorization": "Bearer key"})

    def test_budget_is_never_exceeded_and_lead_days_come_first(self):
        fetcher = FakeFetcher(self.conditions_routes(1000052491, 1000064133))  # nideggen, glees
        result = condicaster.collect(
            self.db, fetcher, crags("nideggen", "glees"), "key", NOW, lead_days=(0, 1), daily_limit=3
        )
        self.assertEqual(result.saved, 3)
        self.assertEqual(self.db.count_today("condicaster", NOW), 3)
        dates = [c[1]["date"] for c in fetcher.calls]
        self.assertEqual(dates, ["2026-12-14", "2026-12-14", "2026-12-15"])
        self.assertTrue(any("budget" in n for n in result.notes))

    def test_existing_snapshot_today_is_skipped_unless_forced(self):
        fetcher = FakeFetcher(self.conditions_routes(1000044430))
        crag = crags("magic-wood")
        condicaster.collect(self.db, fetcher, crag, "key", NOW, lead_days=(0,))
        again = condicaster.collect(self.db, fetcher, crag, "key", NOW, lead_days=(0,))
        self.assertEqual((again.saved, again.skipped), (0, 1))
        forced = condicaster.collect(self.db, fetcher, crag, "key", NOW, lead_days=(0,), force=True)
        self.assertEqual(forced.saved, 1)

    def test_rate_limit_stops_collection(self):
        fetcher = FakeFetcher({f"{self.base}/crags/1000044430/conditions": HttpError(429, "slow", {"Retry-After": "60"})})
        result = condicaster.collect(self.db, fetcher, crags("magic-wood"), "key", NOW, lead_days=(0, 1))
        self.assertEqual(len(fetcher.calls), 1)
        self.assertTrue(any("Retry-After" in n for n in result.notes))

    def test_invalid_key_raises(self):
        fetcher = FakeFetcher({f"{self.base}/crags/1000044430/conditions": HttpError(401, "no", {})})
        with self.assertRaises(condicaster.AuthError):
            condicaster.collect(self.db, fetcher, crags("magic-wood"), "bad", NOW)

    def test_lead_day_out_of_range(self):
        with self.assertRaises(ValueError):
            condicaster.collect(self.db, FakeFetcher(), crags("magic-wood"), "key", NOW, lead_days=(8,))


if __name__ == "__main__":
    unittest.main()
