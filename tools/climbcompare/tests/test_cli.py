import importlib.util
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from climbcompare import cli
from climbcompare.db import Database


class BackupTest(unittest.TestCase):
    def test_backup_is_readable_and_pruned(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "live.sqlite"
            target = Path(tmp) / "backups"
            db = Database(db_file)
            db.add_observation("rocktown", datetime(2026, 12, 14, 10, tzinfo=UTC), "dry")
            db.close()
            target.mkdir()
            for stamp in ("20200101-000000", "20200102-000000"):
                (target / f"climbcompare-{stamp}.sqlite").write_bytes(b"old")

            code = cli.main(["--db", str(db_file), "backup", "--to", str(target), "--keep", "2"])

            self.assertEqual(code, 0)
            files = sorted(p.name for p in target.iterdir())
            self.assertEqual(len(files), 2)
            self.assertNotIn("climbcompare-20200101-000000.sqlite", files)
            copy = Database(target / files[-1])
            self.assertEqual(len(copy.observations()), 1)
            copy.close()


@unittest.skipUnless(importlib.util.find_spec("plotly") is not None, "plotly is not installed")
class HistoryReportCliTest(unittest.TestCase):
    def test_history_report_writes_to_separate_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "live.sqlite"
            output = Path(tmp) / "history.html"
            db = Database(db_file)
            db.add_snapshot(
                "condicaster",
                "rocktown",
                "conditions_hourly",
                {"data": [{"valid_at": "2026-12-14T15:00:00Z", "rain_mm": 0.0, "condiscore": 4.0}]},
                datetime(2026, 12, 14, 8, tzinfo=UTC),
                target="2026-12-14",
            )
            db.close()

            code = cli.main(
                [
                    "--db",
                    str(db_file),
                    "history-report",
                    "--crag",
                    "rocktown",
                    "--html",
                    str(output),
                    "--cdn",
                ]
            )

            self.assertEqual(code, 0)
            self.assertIn("Climbing forecast history", output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
