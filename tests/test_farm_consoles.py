# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path

from services.farm_consoles import (
    REGISTRATION_STATUSES,
    build_onboarding_configure_url,
    parse_registration_consoles,
    status_key_from_label,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "_reg_consoles_raw.html"


def test_registration_status_catalog():
    keys = {key for key, *_ in REGISTRATION_STATUSES}
    assert "preparation" in keys
    assert "documents_failed" in keys
    assert "ready_for_registration" in keys


def test_status_key_from_label():
    assert status_key_from_label("Подготовка") == "preparation"
    assert status_key_from_label("Взяли в работу") == "in_work"
    assert status_key_from_label("Не прошли доки") == "documents_failed"


def test_parse_registration_sample():
    if not SAMPLE.exists():
        return
    targets = parse_registration_consoles(SAMPLE.read_text(encoding="utf-8"))
    assert len(targets) >= 5
    with_uuid = [t for t in targets if t.uuid and t.uuid != "—"]
    assert with_uuid
    assert any(t.status_key for t in targets)


def test_onboarding_configure_url():
    url = build_onboarding_configure_url(
        api_base="https://farm.farmchel.org",
        bearer="tok",
        account_id="1652",
        profile_uuid="b171ec52dece45689152931cc3387e88",
    )
    assert url.startswith("http://127.0.0.1/")
    assert "farmchel-onboard=" in url
    assert "registration-consoles" not in url
    # Bearer must only appear inside the encoded token, not as plaintext query/path.
    before_token = url.split("farmchel-onboard=", 1)[0]
    assert "tok" not in before_token
