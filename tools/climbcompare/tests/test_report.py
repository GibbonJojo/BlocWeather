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
            readings.append(normalize.Reading("blocweather", "rocktown", hour, "wet" if k < 10 else "dry"))
            readings.append(normalize.Reading("climbit", "rocktown", hour, "dry", score=3.0))
        precipitation = {"rocktown": {h: 0.0 for h in hours}}
        saturation = {"rocktown": {h: (0.1, 0.4) for h in hours}}

        page = report.build_html(readings, crags, precipitation, saturation, date(2026, 12, 14), 2, cdn=True)

        self.assertIn("Share of hours called dry", page)
        self.assertIn("id='box-rocktown'", page)
        self.assertNotIn("box-nideggen", page)
        self.assertIn("Do the scores react", page)


if __name__ == "__main__":
    unittest.main()
