"""Generate Google Authenticator compatible TOTP codes from a base32 secret."""

from __future__ import annotations

import hashlib
import hmac
import re
import struct
import time
from urllib.parse import parse_qs, urlparse


PERIOD = 30
DIGITS = 6
_BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def normalize_totp_secret(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text.lower().startswith("otpauth://"):
        try:
            parsed = urlparse(text)
            secret = parse_qs(parsed.query).get("secret", [""])[0]
            if secret:
                return re.sub(r"\s+", "", secret).upper()
        except Exception:
            pass
    return re.sub(r"\s+", "", text).upper()


def _base32_decode(secret: str) -> bytes:
    normalized = normalize_totp_secret(secret).rstrip("=")
    if not normalized:
        raise ValueError("empty secret")
    buffer = 0
    bits_left = 0
    out = bytearray()
    for char in normalized:
        value = _BASE32_ALPHABET.find(char)
        if value < 0:
            raise ValueError(f"invalid base32 char: {char}")
        buffer = (buffer << 5) | value
        bits_left += 5
        if bits_left >= 8:
            bits_left -= 8
            out.append((buffer >> bits_left) & 0xFF)
    return bytes(out)


def totp_valid_for_seconds(timestamp: float | None = None, period: int = PERIOD) -> int:
    now = time.time() if timestamp is None else float(timestamp)
    elapsed = int(now) % period
    return period - elapsed


def generate_totp_code(secret: str, *, timestamp: float | None = None, period: int = PERIOD, digits: int = DIGITS) -> str:
    key = _base32_decode(secret)
    now = time.time() if timestamp is None else float(timestamp)
    counter = int(now // period)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    truncated = (
        ((digest[offset] & 0x7F) << 24)
        | ((digest[offset + 1] & 0xFF) << 16)
        | ((digest[offset + 2] & 0xFF) << 8)
        | (digest[offset + 3] & 0xFF)
    )
    code = truncated % (10**digits)
    return str(code).zfill(digits)


def try_generate_totp(secret: str, *, timestamp: float | None = None) -> tuple[str, int] | None:
    """Return (code, seconds_remaining) or None if secret is invalid."""
    try:
        code = generate_totp_code(secret, timestamp=timestamp)
        return code, totp_valid_for_seconds(timestamp)
    except Exception:
        return None
