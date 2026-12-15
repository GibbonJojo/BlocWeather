"""Selenium-backed 8a.nu API client for authenticated browser sessions."""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

from climbcompare.http import HttpError, Response

LOGIN_URL = "https://www.8a.nu/login"
API_HOST = "www.8a.nu"
CHROME_BINARY_ENV = "EIGHT_A_CHROME_BINARY"
CHROMEDRIVER_ENV = "EIGHT_A_CHROMEDRIVER"


class BrowserError(Exception):
    """Browser setup, login, or in-browser API request failed."""


class SeleniumFetcher:
    def __init__(self, driver, min_interval: float = 2.0):
        self.driver = driver
        self.min_interval = min_interval
        self._last_request = 0.0

    @classmethod
    def login(cls, username: str, password: str, min_interval: float = 2.0) -> SeleniumFetcher:
        if not username or not password:
            raise BrowserError("Both EIGHT_A_USERNAME and EIGHT_A_PASSWORD must be set")

        try:
            from selenium import webdriver
            from selenium.common.exceptions import TimeoutException, WebDriverException
            from selenium.webdriver.common.by import By
            from selenium.webdriver.chrome.service import Service
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.support.ui import WebDriverWait
        except ModuleNotFoundError as exc:
            raise BrowserError("Install the Selenium extra with `pip install '.[browser]'`") from exc

        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        chrome_binary = _configured_executable(CHROME_BINARY_ENV)
        if chrome_binary:
            options.binary_location = chrome_binary
        else:
            for binary in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser"):
                path = shutil.which(binary)
                if path:
                    options.binary_location = path
                    break
        chromedriver = _configured_executable(CHROMEDRIVER_ENV)
        service = Service(executable_path=chromedriver) if chromedriver else Service()
        try:
            driver = webdriver.Chrome(service=service, options=options)
        except WebDriverException as exc:
            raise BrowserError(f"Could not start Chrome for the 8a.nu browser session: {exc}") from exc

        stage = "loading the login form"
        try:
            driver.get(LOGIN_URL)
            wait = WebDriverWait(driver, 30)
            username_input = wait.until(EC.presence_of_element_located((By.ID, "username")))
            password_input = wait.until(EC.presence_of_element_located((By.ID, "password")))
            username_input.send_keys(username)
            password_input.send_keys(password)
            driver.find_element(By.ID, "kc-login").click()
            stage = "waiting for the post-login redirect"
            wait.until(
                lambda browser: (
                    urlsplit(browser.current_url).hostname == API_HOST
                    and urlsplit(browser.current_url).path.rstrip("/") != "/callback"
                )
            )
        except TimeoutException as exc:
            location = _browser_location(driver.current_url)
            driver.quit()
            raise BrowserError(
                f"8a.nu login timed out while {stage}; browser remained at {location}; "
                "check credentials, MFA, and browser access"
            ) from exc
        except WebDriverException as exc:
            driver.quit()
            raise BrowserError(f"Could not complete the 8a.nu browser login: {exc}") from exc

        return cls(driver, min_interval=min_interval)

    def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != API_HOST:
            raise BrowserError("SeleniumFetcher only permits HTTPS requests to www.8a.nu")
        if any(name.lower() == "cookie" for name in (headers or {})):
            raise BrowserError("Use the Selenium login session instead of passing a Cookie header")
        if params:
            query = "&".join(part for part in (parsed.query, urlencode(params)) if part)
            url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment))

        wait = self.min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)

        result = self.driver.execute_async_script(
            """
            const [url, headers, done] = arguments;
            fetch(url, {method: "GET", credentials: "include", headers})
              .then(async response => {
                const text = await response.text();
                const responseHeaders = {};
                response.headers.forEach((value, name) => { responseHeaders[name] = value; });
                done({status: response.status, text, headers: responseHeaders});
              })
              .catch(() => done({error: "Browser fetch failed"}));
            """,
            url,
            headers or {},
        )
        self._last_request = time.monotonic()

        if result.get("error"):
            raise BrowserError(result["error"])
        status = int(result["status"])
        body = result.get("text", "")
        response_headers = result.get("headers") or {}
        if not 200 <= status < 300:
            raise HttpError(status, body, response_headers)
        try:
            data = json.loads(body)
        except (ValueError, TypeError) as exc:
            raise HttpError(status, "8a.nu returned an invalid JSON response", response_headers) from exc
        return Response(data, response_headers, status)

    def close(self) -> None:
        self.driver.quit()


def _configured_executable(env_name: str) -> str | None:
    value = os.environ.get(env_name)
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise BrowserError(f"{env_name} must point to an executable file")
    return str(path)


def _browser_location(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.hostname or 'unknown host'}{parsed.path}"
