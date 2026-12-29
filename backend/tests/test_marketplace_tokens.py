import unittest

from app.marketplace_tokens import decrypt_token, encrypt_token


class MarketplaceTokenEncryptionTests(unittest.TestCase):
    def test_token_round_trip(self):
        token = "provider-access-token-123"
        encrypted = encrypt_token(token)
        self.assertNotEqual(encrypted, token)
        self.assertEqual(decrypt_token(encrypted), token)

    def test_encryption_uses_random_nonce(self):
        first = encrypt_token("same-token")
        second = encrypt_token("same-token")
        self.assertNotEqual(first, second)
        self.assertEqual(decrypt_token(first), "same-token")
        self.assertEqual(decrypt_token(second), "same-token")

    def test_tampered_ciphertext_is_rejected(self):
        encrypted = encrypt_token("secret")
        raw = bytearray(__import__("base64").urlsafe_b64decode(encrypted.encode()))
        raw[-1] ^= 1
        tampered = __import__("base64").urlsafe_b64encode(raw).decode()
        with self.assertRaises(ValueError):
            decrypt_token(tampered)

    def test_empty_token_is_rejected(self):
        with self.assertRaises(ValueError):
            encrypt_token("")


if __name__ == "__main__":
    unittest.main()
