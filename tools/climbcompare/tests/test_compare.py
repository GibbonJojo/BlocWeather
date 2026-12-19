import unittest
from datetime import UTC, date, datetime, timedelta

from climbcompare import compare, normalize
from climbcompare.db import Database
from climbcompare.registry import load_registry
from tests.helpers import NOW

CRAGS = {c.slug: c for c in load_registry()}
ROCKTOWN = CRAGS["rocktown"]  # America/New_York, sandstone
SANDSTONE_DAY = datetime(2026, 12, 14, 15, tzinfo=UTC)  # 10:00 local


def reading(source, state, hour=SANDSTONE_DAY, crag="rocktown", binary_only=False):
    return normalize.Reading(source, crag, hour, state, binary_only)


class NormalizeTest(unittest.TestCase):
    def test_blocweather_uses_mean_saturation(self):
        rows = [
            {"timestamp": "2026-12-14T10:00:00Z", "min_saturation": 0.0, "max_saturation": 0.2},
            {"timestamp": "2026-12-14T11:00:00Z", "min_saturation": 0.0, "max_saturation": 1.0},
            {"timestamp": "2026-12-14T12:00:00Z", "min_saturation": 0.8, "max_saturation": 1.0},
            {"timestamp": "2026-12-14T13:00:00Z", "min_saturation": None, "max_saturation": None},
        ]
        states = [r.state for r in normalize.blocweather_readings(ROCKTOWN, rows)]
        self.assertEqual(states, ["dry", "damp", "wet"])

    def test_sendtemps_index_uses_fahrenheit_and_relative_humidity(self):
        conditions = [
            {"timestamp": "2026-12-14T15:00:00Z", "min_saturation": 0.0, "max_saturation": 0.2},
            {"timestamp": "2026-12-14T16:00:00Z", "min_saturation": 0.0, "max_saturation": 0.2},
        ]
        weather = [
            {"timestamp": "2026-12-14T15:00:00Z", "temperature_c": 10, "humidity_percent": 50},
            {"timestamp": "2026-12-14T16:00:00Z", "temperature_c": 10, "humidity_percent": None},
        ]

        readings = normalize.blocweather_readings(ROCKTOWN, conditions, weather)

        self.assertEqual(readings[0].state, "dry")
        self.assertEqual((readings[0].wetness_min, readings[0].wetness_max), (0.0, 0.2))
        self.assertEqual(readings[0].send_index, 100)
        self.assertIsNone(readings[1].send_index)
        self.assertIsNone(normalize.sendtemps_index(None, 50))

    def test_climbingweather_reads_moisture_factors_only(self):
        def hour(factors):
            return {"time": 1797249600, "climb": {"factors": factors, "label": "Fair"}}

        payload = {"forecast": {"hourly": {"data": [hour(["cold", "wind"]), hour(["sweatingRock"]), hour(["rain"])]}}}
        readings = normalize.climbingweather_readings(ROCKTOWN, payload)
        states = [r.state for r in readings]
        self.assertEqual(states, ["dry", "damp", "wet"])
        self.assertEqual(readings[0].source_label, "Fair")

    def test_climbit_headline_and_rain_in_inches(self):
        def hour(headline, rain=0):
            return {"time": "2026-12-14T05:00", "quantitativePrecipitation": rain, "climbit": {"explanation": {"headline": headline}}}

        payload = {"data": {"area": {"forecasts": {"hourlyForecast": [
            hour("Cold at night"), hour("Too humid"), hour("Rock may still be wet"), hour("Weak sun", rain=0.01),
        ]}}}}
        readings = normalize.climbit_readings(ROCKTOWN, payload)
        self.assertEqual([r.state for r in readings], ["dry", "damp", "wet", "wet"])
        self.assertEqual(readings[0].hour, datetime(2026, 12, 14, 10, tzinfo=UTC))  # 05:00 EST

    def test_climbit_keeps_sandstone_wet_after_rain(self):
        def hour(time, rain=0):
            return {
                "time": time,
                "quantitativePrecipitation": rain,
                "climbit": {"explanation": {"headline": "Weak sun"}},
            }

        payload = {"data": {"area": {"forecasts": {"hourlyForecast": [
            hour("2026-12-14T05:00", rain=0.01),
            hour("2026-12-14T06:00"),
            hour("2026-12-15T04:00"),
            hour("2026-12-15T05:00"),
        ]}}}}
        readings = normalize.climbit_readings(CRAGS["stone-fort"], payload)
        self.assertEqual([reading.state for reading in readings], ["wet", "wet", "wet", "dry"])

    def test_beta_rocks_hourly_flags_then_dry_windows(self):
        flags = {"rain_now": False, "wet_rock_likely": False, "condensation_risk": True, "high_humidity": False}
        payload = {"data": {"conditions": {
            "label": "fair",
            "hourly_conditions": [{"time": "2026-12-14T23:00", "flags": flags}],
            "dry_windows": [
                {"start": "2026-12-15T09:00", "end": "2026-12-15T11:00:00.000Z", "hours": 2},
                {"start": "2026-12-15T12:00", "end": "2026-12-15T13:00:00.000Z", "hours": 1},
            ],
        }}}
        readings = normalize.beta_rocks_readings(ROCKTOWN, payload)
        self.assertEqual(readings[0].state, "damp")
        self.assertEqual(readings[0].source_label, "fair")
        self.assertFalse(readings[0].binary_only)
        later = {r.hour.astimezone(compare._zone(ROCKTOWN.tz)).hour: r.state for r in readings[1:]}
        self.assertEqual(later[9], "dry")
        self.assertEqual(later[10], "dry")
        self.assertEqual(later[11], "damp")
        self.assertNotIn(2, later)  # night hours outside a window are not guessed
        self.assertTrue(all(r.binary_only for r in readings[1:]))


class CompareTest(unittest.TestCase):
    def test_condicaster_hourly_state_comes_from_score_and_keeps_it(self):
        payload = {"data": [
            {"valid_at": "2026-12-14T15:00:00Z", "rain_mm": 0.0, "condiscore": 3.0},
            {"valid_at": "2026-12-14T16:00:00Z", "rain_mm": 0.4, "condiscore": 1.0},
            {"valid_at": "2026-12-14T17:00:00Z", "rain_mm": None, "condiscore": 2.9},
            {"valid_at": "2026-12-14T18:00:00Z", "rain_mm": 0.4, "condiscore": None},
            {"valid_at": "2026-12-14T19:00:00Z", "rain_mm": 0.0, "condiscore": None},
            {"valid_at": "2026-12-14T20:00:00Z", "rain_mm": None, "condiscore": None},
            {"local_date": "2026-12-14", "daytime_condiscore": 3.0},  # daily record: ignored
        ]}
        readings = normalize.condicaster_readings(ROCKTOWN, payload)
        self.assertEqual(
            [(r.state, r.score) for r in readings],
            [("dry", 3.0), ("wet", 1.0), ("damp", 2.9), ("wet", None), ("dry", None)],
        )
        self.assertTrue(all(r.binary_only for r in readings))

    def test_one_snapshot_per_target_date_is_loaded(self):
        db = Database(":memory:")
        day = lambda d, rain, score: {"data": [{"valid_at": f"2026-12-{d}T15:00:00Z", "rain_mm": rain, "condiscore": score}]}
        db.add_snapshot("condicaster", "rocktown", "conditions_hourly", day(14, 0.0, 4), NOW, target="2026-12-14")
        db.add_snapshot("condicaster", "rocktown", "conditions_hourly", day(14, 1.0, 1), NOW + timedelta(hours=1), target="2026-12-14")
        db.add_snapshot("condicaster", "rocktown", "conditions_hourly", day(15, 0.0, 4), NOW, target="2026-12-15")
        readings = normalize.load_readings(db, [ROCKTOWN])
        self.assertEqual([(r.hour.day, r.state) for r in readings], [(14, "wet"), (15, "dry")])

    def test_history_loader_keeps_forecast_vintages_but_latest_loader_does_not(self):
        db = Database(":memory:")

        def payload(score):
            return {
                "data": [
                    {"valid_at": "2026-12-14T10:00:00Z", "rain_mm": 0.0, "condiscore": 5.0},
                    {"valid_at": "2026-12-14T15:00:00Z", "rain_mm": 0.0, "condiscore": score},
                ]
            }

        db.add_snapshot("condicaster", "rocktown", "conditions_hourly", payload(4), NOW, target="2026-12-14")
        db.add_snapshot(
            "condicaster", "rocktown", "conditions_hourly", payload(1), NOW + timedelta(hours=1), target="2026-12-14"
        )

        latest = normalize.load_readings(db, [ROCKTOWN])
        history = normalize.load_history_readings(db, [ROCKTOWN])

        self.assertEqual([reading.score for reading in latest], [5, 1])
        self.assertEqual([entry.reading.score for entry in history], [4, 1])
        self.assertEqual([entry.reading.hour.hour for entry in history], [15, 15])
        self.assertEqual(len({entry.snapshot_id for entry in history}), 2)

    def test_score_by_reference_state(self):
        readings = [
            reading("blocweather", "dry"),
            normalize.Reading("climbit", "rocktown", SANDSTONE_DAY, "dry", score=4.0),
            reading("blocweather", "wet", SANDSTONE_DAY + timedelta(hours=1)),
            normalize.Reading("climbit", "rocktown", SANDSTONE_DAY + timedelta(hours=1), "dry", score=1.0),
        ]
        result = compare.score_by_reference_state(compare.build_index(readings), CRAGS)
        self.assertEqual(result, {"climbit": {"dry": (4.0, 1), "wet": (1.0, 1)}})

    def test_normalized_calls_keep_service_specific_thresholds(self):
        readings = [
            normalize.Reading(
                "blocweather", "rocktown", SANDSTONE_DAY, "dry",
                wetness_min=0.0, wetness_max=0.149, send_index=89,
            ),
            normalize.Reading(
                "blocweather", "rocktown", SANDSTONE_DAY + timedelta(hours=1), "damp",
                wetness_min=0.01, wetness_max=0.40, send_index=129,
            ),
            normalize.Reading("climbit", "rocktown", SANDSTONE_DAY, "dry", score=3.0),
            normalize.Reading("condicaster", "rocktown", SANDSTONE_DAY, "dry", score=2.9),
            normalize.Reading(
                "climbingweather", "rocktown", SANDSTONE_DAY, "dry", source_label="Fair"
            ),
            normalize.Reading(
                "climbingweather", "rocktown", SANDSTONE_DAY + timedelta(hours=1), "dry",
                source_label="Iffy",
            ),
        ]
        calls = compare.assessments(compare.build_index(readings))

        self.assertEqual(calls[("rocktown", SANDSTONE_DAY)]["blocweather"].category, "Good")
        self.assertTrue(calls[("rocktown", SANDSTONE_DAY)]["blocweather"].climbable)
        self.assertEqual(calls[("rocktown", SANDSTONE_DAY)]["sendtemps"].category, "Good")
        self.assertEqual(calls[("rocktown", SANDSTONE_DAY + timedelta(hours=1))]["blocweather"].category, "Bad")
        self.assertFalse(calls[("rocktown", SANDSTONE_DAY + timedelta(hours=1))]["blocweather"].climbable)
        self.assertEqual(calls[("rocktown", SANDSTONE_DAY + timedelta(hours=1))]["sendtemps"].category, "Questionable")
        self.assertTrue(calls[("rocktown", SANDSTONE_DAY + timedelta(hours=1))]["sendtemps"].climbable)
        self.assertEqual(calls[("rocktown", SANDSTONE_DAY)]["climbit"].category, "Decent")
        self.assertTrue(calls[("rocktown", SANDSTONE_DAY)]["climbit"].climbable)
        self.assertEqual(calls[("rocktown", SANDSTONE_DAY)]["condicaster"].category, "Questionable")
        self.assertFalse(calls[("rocktown", SANDSTONE_DAY)]["condicaster"].climbable)
        self.assertEqual(calls[("rocktown", SANDSTONE_DAY)]["climbingweather"].category, "Decent")
        self.assertTrue(calls[("rocktown", SANDSTONE_DAY)]["climbingweather"].climbable)
        self.assertFalse(calls[("rocktown", SANDSTONE_DAY + timedelta(hours=1))]["climbingweather"].climbable)
        self.assertEqual(
            calls[("rocktown", SANDSTONE_DAY + timedelta(hours=1))]["climbingweather"].category,
            "Questionable",
        )

    def test_beta_fair_resolves_from_nearest_non_fair_hour(self):
        hour = SANDSTONE_DAY
        readings = [
            reading("beta_rocks", "wet", hour),
            reading("beta_rocks", "damp", hour + timedelta(hours=1)),
            reading("beta_rocks", "damp", hour + timedelta(hours=2)),
            reading("beta_rocks", "dry", hour + timedelta(hours=4)),
            reading("beta_rocks", "damp", hour + timedelta(hours=5)),
            reading("beta_rocks", "dry", hour + timedelta(hours=6)),
        ]
        calls = compare.assessments(compare.build_index(readings))

        self.assertEqual(calls[("rocktown", hour + timedelta(hours=1))]["beta_rocks"].category, "Questionable")
        self.assertEqual(calls[("rocktown", hour + timedelta(hours=2))]["beta_rocks"].category, "Questionable")
        self.assertEqual(calls[("rocktown", hour + timedelta(hours=5))]["beta_rocks"].category, "Decent")

    def test_climbability_agreement_and_rain_recovery_lag(self):
        hour = SANDSTONE_DAY
        crags = {"rocktown": ROCKTOWN}
        calls = {
            ("rocktown", hour + timedelta(hours=k)): {
                "climbit": compare.Assessment(k >= 2, "Good" if k >= 2 else "Bad", "test"),
                "sendtemps": compare.Assessment(k >= 3, "Good" if k >= 3 else "Bad", "test"),
            }
            for k in range(4)
        }
        agreement = compare.climbability_agreement(calls, crags, date(2026, 12, 14), 1)
        pair = next(stat for stat in agreement if (stat.a, stat.b) == ("climbit", "sendtemps"))
        self.assertEqual(pair.hours, 4)
        self.assertEqual(pair.agree, 0.75)
        self.assertEqual(pair.a_share, 0.5)
        self.assertEqual(pair.b_share, 0.25)
        self.assertEqual(pair.category_hours, 4)
        self.assertEqual(pair.category_agree, 0.75)

        precipitation = {
            "rocktown": {hour: 0.6, hour + timedelta(hours=1): 0.4}
        }
        lags = compare.rain_to_climbable(calls, crags, precipitation, date(2026, 12, 14), 1)
        self.assertEqual(lags["climbit"], (1, 1, 1.0))
        self.assertEqual(lags["sendtemps"], (1, 1, 2.0))
    def test_pairwise_agreement_and_kappa(self):
        hours = [SANDSTONE_DAY + timedelta(hours=k) for k in range(4)]
        a = ["dry", "dry", "wet", "wet"]
        b = ["dry", "damp", "wet", "dry"]
        readings = [reading("blocweather", s, h) for s, h in zip(a, hours)]
        readings += [reading("climbit", s, h) for s, h in zip(b, hours)]
        stat = compare.pairwise(compare.build_index(readings), CRAGS)[0]
        self.assertEqual((stat.a, stat.b, stat.hours), ("blocweather", "climbit", 4))
        self.assertEqual(stat.agree, 0.5)  # hours 0 and 2 agree on dry / not dry
        self.assertEqual(stat.exact3, 0.5)
        self.assertEqual(stat.hard, 0.25)  # wet vs dry in the last hour
        self.assertAlmostEqual(stat.kappa, 0.0)

    def test_nights_are_excluded_by_default(self):
        night = datetime(2026, 12, 14, 5, tzinfo=UTC)  # 00:00 local
        index = compare.build_index([reading("blocweather", "dry", night), reading("climbit", "dry", night)])
        self.assertEqual(compare.pairwise(index, CRAGS), [])
        self.assertEqual(len(compare.pairwise(index, CRAGS, daytime_only=False)), 1)

    def test_binary_only_readings_skip_three_state_metrics(self):
        index = compare.build_index(
            [reading("blocweather", "wet"), reading("beta_rocks", "damp", binary_only=True)]
        )
        stat = compare.pairwise(index, CRAGS)[0]
        self.assertEqual(stat.agree, 1.0)
        self.assertEqual((stat.hours3, stat.exact3), (0, None))

    def test_rain_recovery_needs_full_precipitation_window(self):
        hour = SANDSTONE_DAY
        precipitation = {"rocktown": {hour - timedelta(hours=k): 0.0 for k in range(24)}}
        precipitation["rocktown"][hour - timedelta(hours=5)] = 2.0
        index = compare.build_index([reading("climbit", "dry", hour), reading("blocweather", "wet", hour)])
        result = compare.rain_recovery(index, CRAGS, precipitation)
        self.assertEqual(result, {"climbit": (1, 1), "blocweather": (1, 0)})

        del precipitation["rocktown"][hour - timedelta(hours=23)]  # incomplete window: skipped
        self.assertEqual(compare.rain_recovery(index, CRAGS, precipitation), {})

    def test_accuracy_vs_observations(self):
        index = compare.build_index([reading("climbit", "dry"), reading("blocweather", "wet")])
        observations = [{"crag": "rocktown", "observed_at": "2026-12-14T15:10:00Z", "state": "damp"}]
        accuracy = compare.accuracy_vs_observations(index, observations)
        self.assertEqual(accuracy["climbit"].binary, 0.0)
        self.assertEqual(accuracy["climbit"].false_dry, 1.0)
        self.assertEqual(accuracy["blocweather"].binary, 1.0)
        self.assertIsNone(accuracy["blocweather"].false_wet)

    def test_report_runs_end_to_end_on_loaded_snapshots(self):
        db = Database(":memory:")
        rows = [{"timestamp": "2026-12-14T15:00:00Z", "min_saturation": 0.0, "max_saturation": 0.0}]
        db.add_snapshot("blocweather", "rocktown", "conditions", rows, NOW)
        crags = [ROCKTOWN]
        readings = normalize.load_readings(db, crags)
        report = compare.format_report(readings, crags, {}, db.observations(), date(2026, 12, 14), 1)
        self.assertIn("Rocktown", report)
        self.assertIn("no matching observations", report)
        self.assertIn("Normalized calls and categories", report)
        self.assertIn("Highset: unavailable pending owner approval", report)
        self.assertIn("Time from rain to first climbable call", report)

    def test_sendtemps_index_is_loaded_and_reported_separately_from_wetness(self):
        import csv
        from pathlib import Path
        from tempfile import TemporaryDirectory

        db = Database(":memory:")
        timestamp = "2026-12-14T15:00:00Z"
        db.add_snapshot(
            "blocweather",
            "rocktown",
            "conditions",
            [{"timestamp": timestamp, "min_saturation": 0.0, "max_saturation": 0.2}],
            NOW,
        )
        db.add_snapshot(
            "blocweather",
            "rocktown",
            "weather",
            [{"timestamp": timestamp, "temperature_c": 10, "humidity_percent": 50}],
            NOW,
        )

        readings = normalize.load_readings(db, [ROCKTOWN])
        report = compare.format_report(readings, [ROCKTOWN], {}, db.observations(), date(2026, 12, 14), 1)

        self.assertEqual([(r.state, r.send_index) for r in readings], [("dry", 100)])
        self.assertIn("Mean SendTemps-style index", report)
        self.assertIn("GOOD", report)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "readings.csv"
            compare.write_csv(str(path), readings, [ROCKTOWN])
            with path.open(newline="") as stream:
                csv_reading = next(csv.DictReader(stream))
        self.assertEqual(csv_reading["sendtemps_index"], "100.0")


if __name__ == "__main__":
    unittest.main()
