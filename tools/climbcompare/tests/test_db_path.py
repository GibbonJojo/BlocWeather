from pathlib import Path
import unittest

from climbcompare.db import DEFAULT_DB


class DatabasePathTest(unittest.TestCase):
    def test_default_database_is_in_blocweather_compare_data(self):
        repo_root = Path(__file__).resolve().parents[3]
        self.assertEqual(DEFAULT_DB, repo_root / "compare_data" / "climbcompare.sqlite")
