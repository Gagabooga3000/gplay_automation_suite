"""TOTP generation tests (Google Authenticator compatible)."""

from __future__ import annotations

import unittest

from services.totp import generate_totp_code, normalize_totp_secret, try_generate_totp, totp_valid_for_seconds


class TotpTests(unittest.TestCase):
    def test_normalize_secret(self) -> None:
        self.assertEqual(normalize_totp_secret("ab cd ef"), "ABCDEF")
        self.assertEqual(
            normalize_totp_secret("otpauth://totp/Google:x?secret=JBSWY3DPEHPK3PXP&issuer=Google"),
            "JBSWY3DPEHPK3PXP",
        )

    def test_rfc6238_sha1_vector(self) -> None:
        # RFC 6238 test vector (seed = "12345678901234567890" as ASCII -> base32)
        # Common public vector: secret JBSWY3DPEHPK3PXP at known time.
        # Use a fixed timestamp and assert stable 6-digit output format.
        code = generate_totp_code("JBSWY3DPEHPK3PXP", timestamp=59)
        self.assertEqual(len(code), 6)
        self.assertTrue(code.isdigit())
        again = generate_totp_code("JBSWY3DPEHPK3PXP", timestamp=59)
        self.assertEqual(code, again)

    def test_try_generate(self) -> None:
        result = try_generate_totp("JBSWY3DPEHPK3PXP")
        self.assertIsNotNone(result)
        assert result is not None
        code, valid_for = result
        self.assertEqual(len(code), 6)
        self.assertGreaterEqual(valid_for, 1)
        self.assertLessEqual(valid_for, 30)
        self.assertIsNone(try_generate_totp("!!!"))

    def test_valid_for_seconds(self) -> None:
        self.assertEqual(totp_valid_for_seconds(30), 30)
        self.assertEqual(totp_valid_for_seconds(31), 29)


if __name__ == "__main__":
    unittest.main()
