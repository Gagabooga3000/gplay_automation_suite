from unittest.mock import MagicMock, patch

import requests

from services.antidetect import (
    BROWSER_DOLPHIN,
    BROWSER_OCTO,
    check_dolphin_can_launch,
    check_octo_can_launch,
    detect_browser_type,
    extract_dolphin_id_from_page,
    normalize_browser_type,
    normalize_profile_id,
)


def test_detect_browser_from_profile_prefix():
    assert detect_browser_type(profile="DOLF_LV_02.07.2026.05") == BROWSER_DOLPHIN
    assert detect_browser_type(profile="FARMCHEL_CZ_01.07.2026.06") == BROWSER_OCTO


def test_detect_browser_from_profile_id():
    assert detect_browser_type(profile="OLD_CZ_13.07.2026.05", profile_id="825785265") == BROWSER_DOLPHIN
    assert detect_browser_type(profile="OLD_CZ_13.07.2026.05", profile_id="a6de53ff4f2a4f0e9f2e0c0e0e851533") == BROWSER_OCTO
    # Numeric ID wins over stale explicit=octo
    assert detect_browser_type(profile="OLD_CZ_13.07.2026.05", profile_id="825785265", explicit="octo") == BROWSER_DOLPHIN


def test_detect_browser_from_crm_cell():
    assert detect_browser_type(profile="ANY", browser_cell_text="Dolphin") == BROWSER_DOLPHIN
    assert detect_browser_type(profile="ANY", browser_cell_text="octo") == BROWSER_OCTO


def test_extract_dolphin_id():
    html = "<div>Dolphin ID: 5123456</div>"
    assert extract_dolphin_id_from_page(html) == "5123456"


def test_normalize_ids():
    assert normalize_profile_id("AbCdEf0123456789AbCdEf0123456789", BROWSER_OCTO) == "abcdef0123456789abcdef0123456789"
    assert normalize_profile_id("5123456", BROWSER_DOLPHIN) == "5123456"
    assert normalize_browser_type("dolphin anty") == BROWSER_DOLPHIN


def test_check_octo_can_launch_missing_uuid():
    ok, message = check_octo_can_launch("—", "http://127.0.0.1:58888/api/profiles/start")
    assert ok is False
    assert "UUID" in message


def test_check_octo_can_launch_already_running():
    uuid = "a6de53ff4f2a4f0e9f2e0c0e0e851533"
    payload = [{"uuid": uuid, "debug_port": 9222}]
    mock_response = MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = payload
    with patch("services.antidetect.requests.get", return_value=mock_response) as mocked:
        ok, message = check_octo_can_launch(uuid, "http://127.0.0.1:58888/api/profiles/start")
    assert ok is True
    assert "уже запущено" in message
    assert "9222" in message
    mocked.assert_called_once()


def test_check_octo_can_launch_api_ok():
    uuid = "a6de53ff4f2a4f0e9f2e0c0e0e851533"
    mock_response = MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = []
    with patch("services.antidetect.requests.get", return_value=mock_response):
        ok, message = check_octo_can_launch(uuid, "http://127.0.0.1:58888/api/profiles/start")
    assert ok is True
    assert "запустится" in message


def test_check_octo_can_launch_api_down():
    uuid = "a6de53ff4f2a4f0e9f2e0c0e0e851533"
    with patch("services.antidetect.requests.get", side_effect=requests.ConnectionError("refused")):
        ok, message = check_octo_can_launch(uuid, "http://127.0.0.1:58888/api/profiles/start")
    assert ok is False
    assert "недоступен" in message


def test_check_dolphin_can_launch_missing_id():
    ok, message = check_dolphin_can_launch("—", local_api="http://127.0.0.1:3001/v1.0")
    assert ok is False
    assert "Dolphin ID" in message


def test_check_dolphin_can_launch_api_ok():
    with (
        patch("services.antidetect.probe_dolphin", return_value=(True, "Local OK")),
        patch("services.antidetect.read_dolphin_cdp_env", return_value=("", "")),
    ):
        ok, message = check_dolphin_can_launch("825785265", local_api="http://127.0.0.1:3001/v1.0")
    assert ok is True
    assert "запустится" in message
    assert "825785265" in message
