"""Regression tests for administrator credential storage and lockout."""

import base64
import json
import secrets
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from authentication import (
    CredentialError,
    LoginAttemptLimiter,
    create_credential,
    credential_path,
    require_login,
    verify_credential,
)


class CredentialTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "admin1.json"
        self.password = secrets.token_urlsafe(24)

    def test_credential_round_trip_stores_no_plaintext_password(self) -> None:
        create_credential("admin1", self.password, self.path)
        content = self.path.read_text(encoding="utf-8")
        payload = json.loads(content)

        self.assertNotIn(self.password, content)
        self.assertEqual(payload["algorithm"], "pbkdf2_hmac_sha256")
        self.assertEqual(payload["iterations"], 600_000)
        self.assertEqual(len(base64.b64decode(payload["salt"])), 16)
        self.assertTrue(verify_credential("admin1", "admin1", self.password, self.path))
        self.assertFalse(verify_credential("admin1", "admin2", self.password, self.path))
        self.assertFalse(
            verify_credential("admin1", "admin1", secrets.token_urlsafe(24), self.path)
        )

    def test_concurrent_first_run_does_not_replace_existing_credential(self) -> None:
        first_password = self.password
        second_password = secrets.token_urlsafe(24)
        create_credential("admin1", first_password, self.path)
        with self.assertRaisesRegex(CredentialError, "another process"):
            create_credential("admin1", second_password, self.path)
        self.assertTrue(verify_credential("admin1", "admin1", first_password, self.path))
        self.assertFalse(verify_credential("admin1", "admin1", second_password, self.path))

    def test_short_password_is_rejected_without_creating_file(self) -> None:
        with self.assertRaises(CredentialError):
            create_credential("admin1", secrets.token_urlsafe(4), self.path)
        self.assertFalse(self.path.exists())

    def test_corrupt_or_unsafe_credential_fails_closed(self) -> None:
        self.path.write_text("not json", encoding="utf-8")
        with self.assertRaises(CredentialError):
            verify_credential("admin1", "admin1", self.password, self.path)

        self.path.unlink()
        create_credential("admin1", self.password, self.path)
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["iterations"] = 1
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(CredentialError):
            verify_credential("admin1", "admin1", self.password, self.path)

        payload["iterations"] = 600_000
        payload["salt"] = "not valid base64!"
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(CredentialError):
            verify_credential("admin1", "admin1", self.password, self.path)

        payload["salt"] = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        payload["iterations"] = 1e999
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(CredentialError):
            verify_credential("admin1", "admin1", self.password, self.path)

        payload["iterations"] = 600_000
        payload["username"] = ["admin1"]
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(CredentialError):
            verify_credential("admin1", "admin1", self.password, self.path)

    def test_non_ascii_username_fails_normally(self) -> None:
        create_credential("admin1", self.password, self.path)
        self.assertFalse(verify_credential("admin1", "ådmïn", self.password, self.path))

    def test_oversized_credential_file_is_rejected(self) -> None:
        self.path.write_text(" " * 16_385, encoding="utf-8")
        with self.assertRaisesRegex(CredentialError, "too large"):
            verify_credential("admin1", "admin1", self.password, self.path)

    def test_extremely_large_json_integer_fails_closed(self) -> None:
        self.path.write_text(
            '{"iterations": ' + ("9" * 5_000) + "}",
            encoding="utf-8",
        )
        with self.assertRaises(CredentialError):
            verify_credential("admin1", "admin1", self.password, self.path)

    def test_default_credential_path_is_outside_executable(self) -> None:
        with patch.dict("os.environ", {"LOCALAPPDATA": self.directory.name}):
            path = credential_path("admin2")
        self.assertEqual(
            path,
            Path(self.directory.name) / "SchoolScheduling" / "credentials" / "admin2.json",
        )

    def test_five_failures_lock_login_for_thirty_seconds(self) -> None:
        limiter = LoginAttemptLimiter(attempts=5, lockout_seconds=30)
        for offset in range(4):
            self.assertEqual(limiter.record_failure(now=float(offset)), 0)
        self.assertEqual(limiter.record_failure(now=4.0), 30)
        self.assertEqual(limiter.remaining_seconds(now=18.5), 16)
        self.assertEqual(limiter.remaining_seconds(now=34.0), 0)
        self.assertEqual(limiter.failures, 0)

    def test_unknown_application_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            create_credential("unknown", self.password, self.path)


class LoginAppearanceTests(unittest.TestCase):
    def test_first_run_username_keeps_dark_background_and_light_text(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        entries = []
        original_entry = tk.Entry

        def capture_entry(*args, **kwargs):
            entry = original_entry(*args, **kwargs)
            entries.append(entry)
            return entry

        def inspect_dialog(dialog):
            try:
                username_entry = entries[0]
                self.assertEqual(username_entry.cget("state"), "disabled")
                self.assertEqual(username_entry.get(), application)
                self.assertEqual(username_entry.cget("disabledbackground"), "#292626")
                self.assertEqual(username_entry.cget("disabledforeground"), "#e8e6e3")
                self.assertEqual(
                    username_entry.cget("disabledbackground"), entries[1].cget("background"),
                )
            finally:
                close = dialog.protocol("WM_DELETE_WINDOW")
                dialog.tk.call(close)

        with tempfile.TemporaryDirectory() as directory:
            for application in ("admin1", "admin2"):
                with self.subTest(application=application):
                    entries.clear()
                    path = Path(directory) / f"{application}.json"
                    with patch("authentication.credential_path", return_value=path), \
                         patch("authentication.tk.Entry", side_effect=capture_entry), \
                         patch.object(root, "wait_window", side_effect=inspect_dialog):
                        self.assertFalse(require_login(root, application))
                    self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
