import unittest
from unittest.mock import MagicMock, patch

from app import email as email_module


class SmtpDeliveryTests(unittest.TestCase):
    def test_missing_smtp_host_fails_closed_without_connecting(self):
        with patch.object(email_module.settings, "smtp_host", ""), patch(
            "app.email.smtplib.SMTP"
        ) as smtp:
            self.assertFalse(email_module.send_account_link(
                "seller@example.com", "Verify account", "https://example.com/verify"
            ))
            smtp.assert_not_called()

    def test_smtp_delivery_uses_starttls_and_authentication_when_configured(self):
        server = MagicMock()
        with patch.object(email_module.settings, "smtp_host", "smtp.example.com"), patch.object(
            email_module.settings, "smtp_port", 587
        ), patch.object(email_module.settings, "smtp_username", "smtp-user"), patch.object(
            email_module.settings, "smtp_password", "smtp-app-password"
        ), patch.object(email_module.settings, "smtp_from_email", "no-reply@example.com"), patch.object(
            email_module.settings, "smtp_use_tls", True
        ), patch("app.email.smtplib.SMTP") as smtp:
            smtp.return_value.__enter__.return_value = server
            result = email_module.send_account_link(
                "seller@example.com", "Verify account", "https://example.com/verify?token=abc"
            )
        self.assertTrue(result)
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("smtp-user", "smtp-app-password")
        server.send_message.assert_called_once()


if __name__ == "__main__":
    unittest.main()
