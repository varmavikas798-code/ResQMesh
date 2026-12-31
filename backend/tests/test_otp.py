import json
import os
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-012345678901234567890123456789")
from fastapi import HTTPException
from pydantic import ValidationError

from app import main


class OtpHelperTests(unittest.TestCase):
    def test_normalize_phone_handles_local_and_country_formats(self):
        self.assertEqual(main.normalize_phone("9876543210"), "+919876543210")
        self.assertEqual(main.normalize_phone("919876543210"), "+919876543210")
        self.assertEqual(main.normalize_phone("+919876543210"), "+919876543210")
        self.assertEqual(main.normalize_phone("+1 555 010 1234"), "+15550101234")

    def test_phone_variants_include_legacy_and_normalized(self):
        variants = main.phone_variants("9876543210")
        self.assertIn("9876543210", variants)
        self.assertIn("+919876543210", variants)
        self.assertIn("919876543210", variants)

    def test_verify_model_accepts_optional_sms_otp(self):
        body = main.Verify(email="user@example.com", otp="123456", sms_otp="654321")
        self.assertEqual(body.sms_otp, "654321")
        self.assertIsNone(main.Verify(email="user@example.com", otp="123456").sms_otp)

    def test_verify_model_rejects_bad_sms_otp(self):
        with self.assertRaises(ValidationError):
            main.Verify(email="user@example.com", otp="123456", sms_otp="12ab")


class SmsSendingTests(unittest.TestCase):
    def test_textbelt_success(self):
        with patch.dict(os.environ, {"SMS_PROVIDER": "textbelt", "TEXTBELT_API_KEY": "textbelt"}):
            with patch.object(main, "_post_form", return_value={"success": True}) as post:
                main.send_sms_code("9876543210", "123456")
        fields = post.call_args.args[1]
        self.assertEqual(fields["phone"], "+919876543210")
        self.assertEqual(fields["key"], "textbelt")
        self.assertIn("123456", fields["message"])

    def test_textbelt_failure_returns_503(self):
        with patch.dict(os.environ, {"SMS_PROVIDER": "textbelt"}):
            with patch.object(main, "_post_form", return_value={"success": False, "error": "quota"}):
                with self.assertRaises(HTTPException) as error:
                    main.send_sms_code("9876543210", "123456")
        self.assertEqual(error.exception.status_code, 503)

    def test_fast2sms_payload(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({"return": True}).encode()
        with patch.dict(os.environ, {"SMS_PROVIDER": "fast2sms", "FAST2SMS_API_KEY": "secret-key"}):
            with patch.object(main.urllib.request, "urlopen", return_value=response) as urlopen:
                main.send_sms_code("9876543210", "123456")
        request = urlopen.call_args.args[0]
        body = json.loads(request.data.decode())
        self.assertEqual(body["numbers"], "9876543210")
        self.assertEqual(body["variables_values"], "123456")
        self.assertEqual(body["route"], "otp")
        self.assertEqual(request.get_header("Authorization"), "secret-key")

    def test_twilio_requires_credentials(self):
        with patch.dict(os.environ, {"SMS_PROVIDER": "twilio"}, clear=False):
            os.environ.pop("TWILIO_ACCOUNT_SID", None)
            os.environ.pop("TWILIO_AUTH_TOKEN", None)
            os.environ.pop("TWILIO_FROM_NUMBER", None)
            with self.assertRaises(HTTPException) as error:
                main.send_sms_code("+15550101234", "123456")
        self.assertEqual(error.exception.status_code, 503)

    def test_unknown_provider_returns_503(self):
        with patch.dict(os.environ, {"SMS_PROVIDER": "nope"}):
            with self.assertRaises(HTTPException) as error:
                main.send_sms_code("9876543210", "123456")
        self.assertEqual(error.exception.status_code, 503)

    def test_email_missing_config_returns_503(self):
        with patch.dict(os.environ, {"SMTP_HOST": "", "SMTP_FROM": "", "SMTP_USER": "", "SMTP_PASSWORD": ""}):
            with self.assertRaises(HTTPException) as error:
                main.send_email_code("user@example.com", "123456")
        self.assertEqual(error.exception.status_code, 503)

    def test_gmail_defaults_to_gmail_smtp_with_app_password(self):
        smtp = MagicMock()
        with patch.dict(os.environ, {
            "SMTP_HOST": "", "SMTP_FROM": "", "SMTP_PORT": "",
            "SMTP_USER": "sender@gmail.com", "SMTP_PASSWORD": "app-password",
        }):
            with patch.object(main.smtplib, "SMTP", return_value=smtp) as smtp_cls:
                main.send_email_code("user@example.com", "123456")
        self.assertEqual(smtp_cls.call_args.args[0], "smtp.gmail.com")
        self.assertEqual(smtp_cls.call_args.args[1], 587)
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("sender@gmail.com", "app-password")
        smtp.send_message.assert_called_once()
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["From"], "sender@gmail.com")
        self.assertIn("123456", message.get_content())


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def first(self):
        return self.row

    def mappings(self):
        return self

    def all(self):
        return self.row or []


class FakeSession:
    def __init__(self, mapping_row=None):
        self.mapping_row = mapping_row
        self.calls = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, params or {}))
        if "SELECT code,sms_code,payload" in sql:
            return FakeResult(self.mapping_row)
        return FakeResult(None)


@contextmanager
def yield_session(session):
    yield session


class RegistrationFlowTests(unittest.TestCase):
    def register_body(self):
        return main.Register(
            name="Test User",
            email="New@Example.com",
            phone="9876543210",
            password="secret123",
            qualification="Doctor",
        )

    def test_register_demo_returns_email_code_only(self):
        session = FakeSession()
        with patch.object(main, "DEMO_MODE", True):
            with patch.object(main, "db", side_effect=lambda: yield_session(session)):
                with patch.object(main, "send_email_code") as email:
                    with patch.object(main, "send_sms_code") as sms:
                        result = main.register(self.register_body())
        self.assertRegex(result["demo_otp"], r"^\d{6}$")
        self.assertNotIn("demo_sms_otp", result)
        email.assert_not_called()
        sms.assert_not_called()
        insert_params = session.calls[-1][1]
        self.assertEqual(insert_params["e"], "new@example.com")
        self.assertIn("+919876543210", insert_params["p"])
        self.assertNotIn("sc", insert_params)

    def test_register_real_sends_email_only(self):
        session = FakeSession()
        with patch.object(main, "DEMO_MODE", False):
            with patch.object(main, "db", side_effect=lambda: yield_session(session)):
                with patch.object(main, "send_email_code") as email:
                    with patch.object(main, "send_sms_code") as sms:
                        result = main.register(self.register_body())
        self.assertNotIn("demo_otp", result)
        self.assertNotIn("demo_sms_otp", result)
        email.assert_called_once()
        sms.assert_not_called()
        self.assertEqual(email.call_args.args[0], "new@example.com")
        self.assertRegex(email.call_args.args[1], r"^\d{6}$")

    def verify_row(self):
        return {
            "code": "111111",
            "sms_code": "222222",
            "payload": {
                "name": "Test User",
                "phone": "+919876543210",
                "password": "hashed",
                "qualification": "Doctor",
            },
        }

    def test_verify_requires_both_codes_and_marks_phone_verified(self):
        session = FakeSession(self.verify_row())
        with patch.object(main, "db", side_effect=lambda: yield_session(session)):
            result = main.verify(
                main.Verify(email="new@example.com", otp="111111", sms_otp="222222")
            )
        self.assertTrue(result["user"]["phone_verified"])
        self.assertEqual(result["user"]["phone"], "+919876543210")
        self.assertTrue(result["token"])
        insert_params = next(p for sql, p in session.calls if "INSERT INTO users" in sql)
        self.assertTrue(insert_params["pv"])

    def test_verify_rejects_wrong_sms_code(self):
        session = FakeSession(self.verify_row())
        with patch.object(main, "db", side_effect=lambda: yield_session(session)):
            with self.assertRaises(HTTPException) as error:
                main.verify(main.Verify(email="new@example.com", otp="111111", sms_otp="999999"))
        self.assertEqual(error.exception.status_code, 400)
        self.assertFalse(any("INSERT INTO users" in sql for sql, _ in session.calls))

    def test_verify_without_sms_code_stays_phone_unverified(self):
        session = FakeSession(self.verify_row())
        with patch.object(main, "db", side_effect=lambda: yield_session(session)):
            result = main.verify(main.Verify(email="new@example.com", otp="111111"))
        self.assertFalse(result["user"]["phone_verified"])

    def test_verify_email_only_registration_row(self):
        row = self.verify_row()
        row["sms_code"] = None
        session = FakeSession(row)
        with patch.object(main, "db", side_effect=lambda: yield_session(session)):
            result = main.verify(main.Verify(email="new@example.com", otp="111111"))
        self.assertFalse(result["user"]["phone_verified"])
        self.assertTrue(result["token"])


if __name__ == "__main__":
    unittest.main()
