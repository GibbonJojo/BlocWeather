import importlib.util
import unittest
from datetime import UTC, date, datetime, timedelta

from climbcompare import normalize
from climbcompare.registry import load_registry

HAS_PLOTLY = importlib.util.find_spec("plotly") is not None
CRAGS = {c.slug: c for c in load_registry()}
FIRST = datetime(2026, 12, 14, 8, tzinfo=UTC)


@unittest.skipUnless(HAS_PLOTLY, "plotly is not installed")
class ReportTest(unittest.TestCase):
    def test_html_contains_overview_and_crag_explorer(self):
        from climbcompare import report

        crags = [CRAGS["rocktown"], CRAGS["nideggen"]]  # nideggen has no data and must be skipped
        hours = [FIRST + timedelta(hours=k) for k in range(30)]
        readings = []
        for k, hour in enumerate(hours):
            readings.append(
                normalize.Reading(
                    "blocweather",
                    "rocktown",
                    hour,
                    "wet" if k < 10 else "dry",
                    send_index=100,
                )
            )
            readings.append(normalize.Reading("climbit", "rocktown", hour, "dry", score=3.0))
        precipitation = {"rocktown": {h: 1.0 if k == 0 else 0.0 for k, h in enumerate(hours)}}
        saturation = {"rocktown": {h: (0.1, 0.4) for h in hours}}

        page = report.build_html(readings, crags, precipitation, saturation, date(2026, 12, 14), 2, cdn=True)

        self.assertIn("Share of hours called dry", page)
        self.assertIn("id='box-rocktown'", page)
        self.assertNotIn("box-nideggen", page)
        self.assertNotIn("Do the scores react", page)
        self.assertNotIn("Called dry shortly after rain", page)
        self.assertIn("Normalized category mix", page)
        self.assertIn("Climbable calls by service", page)
        self.assertIn("Agreement between sources (normalized climbability)", page)
        self.assertIn("Agreement on normalized categories", page)
        self.assertIn("Time to climbable after rain", page)
        self.assertIn("fig-category-mix", page)
        self.assertIn("fig-climbable-share", page)
        self.assertIn("fig-climbability-agreement", page)
        self.assertIn("fig-category-agreement", page)
        self.assertIn("fig-rain-to-climbable", page)
        self.assertIn("Highset", page)
        self.assertIn("<details>", page)
        self.assertIn("Questionable", page)
        self.assertIn("SendTemps: &lt;=129 is climbable", page)
        self.assertIn("normalized Decent, climbable yes", page)
        self.assertIn("SendTemps-style index 100.0", page)

    def test_history_report_shows_vintages_and_deduplicated_hours(self):
        from climbcompare import report

        valid_hour = FIRST + timedelta(hours=7)
        first = normalize.HistoricalReading(
            normalize.Reading("climbit", "rocktown", valid_hour, "dry", score=2.0),
            1,
            valid_hour - timedelta(hours=6),
            None,
        )
        revised = normalize.HistoricalReading(
            normalize.Reading("climbit", "rocktown", valid_hour, "dry", score=4.0),
            2,
            valid_hour - timedelta(hours=2),
            None,
        )

        page = report.build_history_html([first, revised], [CRAGS["rocktown"]], cdn=True)

        self.assertIn("2 forecast-hour vintage records", page)
        self.assertIn("1 latest-per-valid-hour records", page)
        self.assertIn("Normalized category mix — every vintage", page)
        self.assertIn("Climbability by snapshot date", page)
        self.assertIn("Normalized category mix — latest per valid hour", page)
        self.assertIn("fig-history-vintage-categories", page)
        self.assertIn("fig-history-unique-climbable", page)


if __name__ == "__main__":
    unittest.main()
