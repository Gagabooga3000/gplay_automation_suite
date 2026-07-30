from services.antidetect import (
    BROWSER_DOLPHIN,
    BROWSER_OCTO,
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
