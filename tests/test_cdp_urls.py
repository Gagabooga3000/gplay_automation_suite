"""Unit tests for CDP URL helpers used by «Открыть сайты»."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from services.antidetect import (
    APP_PASSWORDS_URL,
    QUICK_SITE_URLS,
    cdp_http_base,
    open_url_via_cdp,
    open_urls_via_cdp,
)


class CdpUrlTests(unittest.TestCase):
    def test_cdp_http_base(self) -> None:
        self.assertEqual(cdp_http_base("http://127.0.0.1:9222"), "http://127.0.0.1:9222")
        self.assertEqual(
            cdp_http_base("ws://127.0.0.1:9222/devtools/browser/abc"),
            "http://127.0.0.1:9222",
        )
        self.assertEqual(cdp_http_base(""), "")

    def test_quick_site_urls(self) -> None:
        self.assertIn("https://app-privacy-policy-generator.firebaseapp.com/", QUICK_SITE_URLS)
        self.assertIn("https://myaccount.google.com/", QUICK_SITE_URLS)
        self.assertEqual(APP_PASSWORDS_URL, "https://myaccount.google.com/apppasswords")

    @patch("services.antidetect.requests.request")
    def test_open_url_via_cdp_put(self, request_mock: MagicMock) -> None:
        response = MagicMock()
        response.status_code = 200
        response.text = "{}"
        request_mock.return_value = response
        ok, detail = open_url_via_cdp("http://127.0.0.1:9222", "https://myaccount.google.com/")
        self.assertTrue(ok)
        self.assertEqual(detail, "ok")
        args, kwargs = request_mock.call_args
        self.assertEqual(args[0], "PUT")
        self.assertTrue(str(args[1]).startswith("http://127.0.0.1:9222/json/new?https://myaccount.google.com/"))

    @patch("services.antidetect.open_url_via_cdp")
    def test_open_urls_via_cdp(self, open_one: MagicMock) -> None:
        open_one.side_effect = [(True, "ok"), (True, "ok")]
        ok, message = open_urls_via_cdp("http://127.0.0.1:9222", QUICK_SITE_URLS)
        self.assertTrue(ok)
        self.assertIn("2", message)
        self.assertEqual(open_one.call_count, 2)


if __name__ == "__main__":
    unittest.main()
