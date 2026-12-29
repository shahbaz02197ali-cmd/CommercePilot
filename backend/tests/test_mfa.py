import unittest

from app.mfa import (
    create_recovery_codes,
    decrypt_secret,
    encrypt_secret,
    new_totp_secret,
    recovery_code_hash,
    totp_code,
    verify_totp,
)


class MfaPrimitiveTests(unittest.TestCase):
    def test_encrypted_secret_round_trip_and_ciphertext_is_not_plaintext(self):
        secret = new_totp_secret()
        encrypted = encrypt_secret(secret)
        self.assertNotIn(secret, encrypted)
        self.assertEqual(decrypt_secret(encrypted), secret)

    def test_totp_accepts_current_code_and_rejects_invalid_code(self):
        secret = new_totp_secret()
        now = 1_800_000_000
        code = totp_code(secret, now)
        self.assertTrue(verify_totp(secret, code, now))
        self.assertFalse(verify_totp(secret, "000000", now) if code != "000000" else verify_totp(secret, "111111", now))

    def test_recovery_codes_are_random_and_hash_normalizes_format(self):
        codes = create_recovery_codes()
        self.assertEqual(len(codes), 10)
        self.assertEqual(len(set(codes)), 10)
        self.assertEqual(recovery_code_hash(codes[0]), recovery_code_hash(codes[0].lower()))
        self.assertNotEqual(recovery_code_hash(codes[0]), recovery_code_hash(codes[1]))


if __name__ == "__main__":
    unittest.main()
