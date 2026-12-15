from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from climbcompare import cli
from climbcompare.eight_a_browser import (
    BrowserError,
    SeleniumFetcher,
    _browser_location,
    _configured_executable,
)
from climbcompare.http import HttpError


class FakeDriver:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def execute_async_script(self, script, url, headers):
        self.calls.append((script, url, headers))
        return self.result


class SeleniumFetcherTest(unittest.TestCase):
    def test_get_uses_browser_credentials_and_decodes_json(self):
        driver = FakeDriver({"status": 200, "text": '{"ok": true}', "headers": {"content-type": "application/json"}})
        fetcher = SeleniumFetcher(driver, min_interval=0)

        response = fetcher.get(
            "https://www.8a.nu/api/unification/outdoor/v1/web/crags/test/ascents",
            {"pageIndex": 2},
        )

        self.assertEqual(response.data, {"ok": True})
        self.assertEqual(response.status, 200)
        self.assertIn("credentials: \"include\"", driver.calls[0][0])
        self.assertEqual(
            driver.calls[0][1],
            "https://www.8a.nu/api/unification/outdoor/v1/web/crags/test/ascents?pageIndex=2",
        )

    def test_http_errors_preserve_status_and_body(self):
        fetcher = SeleniumFetcher(FakeDriver({"status": 403, "text": "forbidden", "headers": {}}), min_interval=0)

        with self.assertRaises(HttpError) as raised:
            fetcher.get("https://www.8a.nu/api/test")

        self.assertEqual((raised.exception.status, raised.exception.body), (403, "forbidden"))

    def test_only_8a_https_urls_are_allowed(self):
        fetcher = SeleniumFetcher(FakeDriver({}), min_interval=0)

        for url in ("http://www.8a.nu/api/test", "https://example.com/api/test"):
            with self.subTest(url=url), self.assertRaises(BrowserError):
                fetcher.get(url)

    def test_browser_managed_cookies_cannot_be_overridden(self):
        fetcher = SeleniumFetcher(FakeDriver({}), min_interval=0)

        with self.assertRaises(BrowserError):
            fetcher.get("https://www.8a.nu/api/test", headers={"Cookie": "session=secret"})

    def test_configured_binary_must_exist_and_be_executable(self):
        with TemporaryDirectory() as directory:
            binary = Path(directory) / "chrome"
            binary.write_text("test", encoding="utf-8")
            binary.chmod(0o755)
            with patch.dict(os.environ, {"EIGHT_A_CHROME_BINARY": str(binary)}):
                self.assertEqual(_configured_executable("EIGHT_A_CHROME_BINARY"), str(binary))

            binary.chmod(0o644)
            with patch.dict(os.environ, {"EIGHT_A_CHROME_BINARY": str(binary)}):
                with self.assertRaises(BrowserError):
                    _configured_executable("EIGHT_A_CHROME_BINARY")

    def test_browser_location_omits_query_and_fragment(self):
        self.assertEqual(
            _browser_location("https://www.8a.nu/callback?code=secret#result"),
            "www.8a.nu/callback",
        )

    def test_cli_uses_and_closes_selenium_session_when_credentials_are_set(self):
        class FakeSession:
            closed = False

            def close(self):
                self.closed = True

        session = FakeSession()
        env = {"EIGHT_A_USERNAME": "test-user", "EIGHT_A_PASSWORD": "test-password"}
        with patch.dict(os.environ, env, clear=True), patch.object(
            SeleniumFetcher, "login", return_value=session
        ) as login:
            with cli._eight_a_client() as (fetcher, headers):
                self.assertIs(fetcher, session)
                self.assertIsNone(headers)
            self.assertTrue(session.closed)
        login.assert_called_once_with("test-user", "test-password", min_interval=2.0)

    def test_cli_rejects_partial_selenium_credentials(self):
        with patch.dict(os.environ, {"EIGHT_A_USERNAME": "test-user"}, clear=True):
            with self.assertRaises(BrowserError):
                with cli._eight_a_client():
                    self.fail("client should not be created")


if __name__ == "__main__":
    unittest.main()
