"""Tests for Dolphin CDP env helpers used by attach workflow."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from services.antidetect import (
    extract_dolphin_endpoint,
    read_dolphin_cdp_env,
    resolve_dolphin_cdp_endpoint,
    save_dolphin_cdp_env,
)
from services import antidetect as antidetect_mod


def test_extract_dolphin_endpoint():
    assert (
        extract_dolphin_endpoint(
            {"success": True, "automation": {"port": 50568, "wsEndpoint": "/devtools/browser/abc"}}
        )
        == "ws://127.0.0.1:50568/devtools/browser/abc"
    )
    assert extract_dolphin_endpoint({"port": 9222}) == "http://127.0.0.1:9222"
    assert (
        extract_dolphin_endpoint(
            {"automation": {"port": 50568, "wsEndpoint": "ws://127.0.0.1:50568/devtools/browser/abc"}}
        )
        == "ws://127.0.0.1:50568/devtools/browser/abc"
    )


def test_save_and_read_dolphin_cdp_env(tmp_path: Path | None = None):
    env_path = Path("data") / "_test_dolphin.env"
    env_path.parent.mkdir(parents=True, exist_ok=True)
    if env_path.exists():
        env_path.unlink()
    save_dolphin_cdp_env("5123456", "ws://127.0.0.1:50568/devtools/browser/x", env_path=env_path)
    profile_id, endpoint = read_dolphin_cdp_env(env_path=env_path)
    assert profile_id == "5123456"
    assert endpoint.startswith("ws://127.0.0.1:50568")
    env_path.unlink(missing_ok=True)


def test_resolve_dolphin_cdp_from_memory():
    antidetect_mod._DOLPHIN_CDP_BY_ID["825785403"] = "http://127.0.0.1:9222"
    try:
        with (
            patch("services.antidetect.dolphin_cdp_alive", return_value=True),
            patch("services.antidetect.save_dolphin_cdp_env"),
        ):
            endpoint, error = resolve_dolphin_cdp_endpoint("http://127.0.0.1:3001/v1.0", "825785403")
        assert error == ""
        assert endpoint == "http://127.0.0.1:9222"
    finally:
        antidetect_mod._DOLPHIN_CDP_BY_ID.pop("825785403", None)


def test_resolve_dolphin_cdp_from_already_running_start():
    antidetect_mod._DOLPHIN_CDP_BY_ID.clear()
    response = MagicMock()
    response.status_code = 400
    data = {"success": False, "error": "already running", "automation": {"port": 50568}}
    with (
        patch("services.antidetect.read_dolphin_cdp_env", return_value=("", "")),
        patch("services.antidetect.dolphin_cdp_alive", return_value=True),
        patch("services.antidetect.save_dolphin_cdp_env") as saved,
        patch("services.antidetect.ensure_dolphin_auth", return_value=(True, "ok")),
        patch("services.antidetect._dolphin_get_profile", return_value={}),
        patch("services.antidetect._dolphin_start_request", return_value=(response, data)),
    ):
        endpoint, error = resolve_dolphin_cdp_endpoint(
            "http://127.0.0.1:3001/v1.0",
            "825785403",
            token="tok",
        )
    assert error == ""
    assert endpoint == "http://127.0.0.1:50568"
    saved.assert_called()


if __name__ == "__main__":
    test_extract_dolphin_endpoint()
    test_save_and_read_dolphin_cdp_env()
    test_resolve_dolphin_cdp_from_memory()
    test_resolve_dolphin_cdp_from_already_running_start()
    print("ok")
