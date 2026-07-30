"""Tests for Dolphin CDP env helpers used by attach workflow."""

from __future__ import annotations

from pathlib import Path

from services.antidetect import (
    extract_dolphin_endpoint,
    read_dolphin_cdp_env,
    save_dolphin_cdp_env,
)


def test_extract_dolphin_endpoint():
    assert (
        extract_dolphin_endpoint(
            {"success": True, "automation": {"port": 50568, "wsEndpoint": "/devtools/browser/abc"}}
        )
        == "ws://127.0.0.1:50568/devtools/browser/abc"
    )
    assert extract_dolphin_endpoint({"port": 9222}) == "http://127.0.0.1:9222"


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


if __name__ == "__main__":
    test_extract_dolphin_endpoint()
    test_save_and_read_dolphin_cdp_env()
    print("ok")
