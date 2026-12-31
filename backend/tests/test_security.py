import os
import unittest
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-012345678901234567890123456789")
from fastapi import HTTPException
from app import main


class SecurityTests(unittest.TestCase):
    def test_dashboard_requires_configured_key(self):
        with patch.dict(os.environ, {"DASHBOARD_API_KEY": "x" * 32}):
            with self.assertRaises(HTTPException) as error:
                main.dashboard_access("wrong")
            self.assertEqual(error.exception.status_code, 401)
            main.dashboard_access("x" * 32)

    def test_missing_dashboard_key_fails_closed(self):
        with patch.dict(os.environ, {"DASHBOARD_API_KEY": ""}):
            with self.assertRaises(HTTPException):
                main.dashboard_access(None)

    def test_location_bounds(self):
        with self.assertRaises(ValueError):
            main.Location(latitude=91, longitude=0)

    def test_push_tokens_are_not_returned(self):
        self.assertEqual(main.public_responder({"name": "test", "fcm_token": "secret"}), {"name": "test"})

    def test_token_has_expiry(self):
        payload = main.jwt.decode(main.token("test-id"), main.SECRET, algorithms=["HS256"])
        self.assertEqual(payload["sub"], "test-id")
        self.assertIn("exp", payload)


if __name__ == "__main__":
    unittest.main()
