"""Authentication helpers shared by the admin applications."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import math
import os
import secrets
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk


_CREDENTIAL_VERSION = 1
_PBKDF2_ITERATIONS = 600_000
_MINIMUM_PASSWORD_LENGTH = 12
_MAX_LOGIN_ATTEMPTS = 5
_LOCKOUT_SECONDS = 30
_SUPPORTED_APPLICATIONS = {"admin1", "admin2"}


class CredentialError(ValueError):
    """Raised when a stored credential cannot be read or validated."""


class LoginAttemptLimiter:
    """Apply an in-memory delay after repeated failed login attempts."""

    def __init__(self, attempts: int = _MAX_LOGIN_ATTEMPTS,
                 lockout_seconds: int = _LOCKOUT_SECONDS) -> None:
        self.attempts = attempts
        self.lockout_seconds = lockout_seconds
        self.failures = 0
        self.locked_until = 0.0

    def remaining_seconds(self, now: float | None = None) -> int:
        current = time.monotonic() if now is None else now
        remaining = self.locked_until - current
        if remaining <= 0:
            if self.locked_until:
                self.failures = 0
                self.locked_until = 0.0
            return 0
        return math.ceil(remaining)

    def record_failure(self, now: float | None = None) -> int:
        current = time.monotonic() if now is None else now
        self.remaining_seconds(current)
        self.failures += 1
        if self.failures >= self.attempts:
            self.locked_until = current + self.lockout_seconds
        return self.remaining_seconds(current)


def credential_path(application: str, data_root: Path | None = None) -> Path:
    """Return the per-application credential file outside the executable."""
    _validate_application(application)
    if data_root is None:
        local_data = os.environ.get("LOCALAPPDATA")
        data_root = Path(local_data) if local_data else Path.home() / ".school-scheduling"
    return data_root / "SchoolScheduling" / "credentials" / f"{application}.json"


def create_credential(application: str, password: str,
                      path: Path | None = None) -> Path:
    """Create an atomic PBKDF2 credential file for one administrator."""
    _validate_application(application)
    if len(password) < _MINIMUM_PASSWORD_LENGTH:
        raise CredentialError(
            f"Password must contain at least {_MINIMUM_PASSWORD_LENGTH} characters"
        )
    destination = path or credential_path(application)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    payload = {
        "version": _CREDENTIAL_VERSION,
        "username": application,
        "algorithm": "pbkdf2_hmac_sha256",
        "iterations": _PBKDF2_ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "password_hash": base64.b64encode(digest).decode("ascii"),
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    )
    try:
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        try:
            temporary.chmod(0o600)
        except OSError:
            pass
        try:
            os.link(temporary, destination)
        except FileExistsError as error:
            raise CredentialError(
                "Administrator credentials were configured by another process; restart and log in"
            ) from error
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return destination


def verify_credential(application: str, username: str, password: str,
                      path: Path | None = None) -> bool:
    """Verify a password without exposing the stored digest."""
    _validate_application(application)
    payload = _load_credential(path or credential_path(application))
    try:
        version = payload["version"]
        stored_username = payload["username"]
        algorithm = payload["algorithm"]
        raw_iterations = payload["iterations"]
        encoded_salt = payload["salt"]
        encoded_hash = payload["password_hash"]
        if type(version) is not int or not isinstance(stored_username, str):
            raise TypeError
        if not all(isinstance(value, str) for value in (
            algorithm, encoded_salt, encoded_hash,
        )):
            raise TypeError
        if type(raw_iterations) is not int:
            raise TypeError
        iterations = raw_iterations
        salt = base64.b64decode(encoded_salt, validate=True) # type: ignore
        expected = base64.b64decode(encoded_hash, validate=True) # type: ignore
    except (KeyError, TypeError, ValueError, OverflowError, binascii.Error) as error:
        raise CredentialError("The credential file is invalid") from error
    if version != _CREDENTIAL_VERSION:
        raise CredentialError("The credential file version is not supported")
    if algorithm != "pbkdf2_hmac_sha256":
        raise CredentialError("The credential file uses an unsupported algorithm")
    if not 100_000 <= iterations <= 2_000_000 or len(salt) != 16 or len(expected) != 32:
        raise CredentialError("The credential file contains unsafe parameters")
    try:
        username_bytes = username.strip().encode("utf-8")
        stored_username_bytes = stored_username.encode("utf-8")
        password_bytes = password.encode("utf-8")
    except UnicodeError as error:
        raise CredentialError("The credential file contains invalid text") from error
    actual = hashlib.pbkdf2_hmac(
        "sha256", password_bytes, salt, iterations
    )
    username_matches = hmac.compare_digest(username_bytes, stored_username_bytes)
    return username_matches and hmac.compare_digest(actual, expected)


def _validate_application(application: str) -> None:
    if application not in _SUPPORTED_APPLICATIONS:
        raise ValueError(f"Unsupported application '{application}'")


def _load_credential(path: Path) -> dict[str, object]:
    try:
        if path.stat().st_size > 16_384:
            raise CredentialError("The credential file is too large")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise CredentialError("No administrator credential has been configured") from error
    except CredentialError:
        raise
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as error:
        raise CredentialError(f"Could not read the credential file: {error}") from error
    if not isinstance(payload, dict):
        raise CredentialError("The credential file is invalid")
    return payload


LAST_AUTHENTICATED_USER: dict[str, object] | None = None


def require_login(root: tk.Tk, application: str, db: object | None = None) -> bool:
    """Block startup until an administrator logs in or creates first-run credentials."""
    global LAST_AUTHENTICATED_USER
    LAST_AUTHENTICATED_USER = None
    _validate_application(application)
    stored_path = credential_path(application)
    setup_required = not stored_path.exists()
    def forgot_password() -> None:
        if db is None or not hasattr(db, "get_user") or not hasattr(db, "reset_password_with_recovery"):
            messagebox.showinfo(
                "Password Recovery",
                "Contact your Master Admin to reset your password.",
                parent=dialog,
            )
            return
        from tkinter import simpledialog
        uname = username.get().strip() or simpledialog.askstring(
            "Password Recovery", "Enter your username:", parent=dialog
        )
        if not uname:
            return
        user = db.get_user(uname)
        if not user or not user.get("recovery_question"):
            messagebox.showerror(
                "Password Recovery",
                "No recovery question is configured for this account. Contact your Master Admin.",
                parent=dialog,
            )
            return
        answer = simpledialog.askstring(
            "Password Recovery",
            f"Security Question:\n{user['recovery_question']}",
            parent=dialog,
        )
        if not answer:
            return
        new_pw = simpledialog.askstring(
            "Password Recovery", "Enter new password:", show="*", parent=dialog
        )
        if not new_pw:
            return
        if db.reset_password_with_recovery(uname, answer, new_pw):
            messagebox.showinfo("Password Recovery", "Password updated. You can now log in.", parent=dialog)
        else:
            messagebox.showerror("Password Recovery", "Incorrect recovery answer.", parent=dialog)

    if not setup_required:
        tk.Button(
            button_row,
            text="Forgot Password?",
            command=forgot_password,
            relief="flat",
            cursor="hand2",
        ).pack(side="left", padx=(0, 8))
        try:
            verify_credential(application, application, "", stored_path)
        except CredentialError as error:
            messagebox.showerror(
                "Credential Error",
                f"{error}\n\nCredential file:\n{stored_path}",
                parent=root,
            )
            return False

    dialog = tk.Toplevel(root)
    dialog.title(f"{application.title()} {'Setup' if setup_required else 'Login'}")
    dialog.grab_set()
    dialog.attributes("-topmost", True)
    dialog.resizable(False, False)

    bg_color = "#1f1e1d"
    panel_color = "#171616"
    text_color = "#e8e6e3"
    entry_bg = "#292626"
    accent_color = "#2563eb"
    accent_hover = "#1d4ed8"
    dialog.configure(bg=bg_color)

    style = ttk.Style(dialog)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("Dark.TFrame", background=panel_color)
    style.configure(
        "Dark.TLabel", background=panel_color, foreground=text_color,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Title.TLabel", background=panel_color, foreground=text_color,
        font=("Segoe UI", 16, "bold"),
    )
    style.configure(
        "Subtitle.TLabel", background=panel_color, foreground="#94a3b8",
        font=("Segoe UI", 9),
    )

    outer_frame = tk.Frame(dialog, bg=bg_color, padx=20, pady=20)
    outer_frame.pack(fill="both", expand=True)
    frame = ttk.Frame(outer_frame, style="Dark.TFrame", padding=24)
    frame.pack(fill="both", expand=True)

    title = f"{application.title()} {'First-run setup' if setup_required else 'Login'}"
    subtitle = (
        "Create a private administrator password for this application."
        if setup_required else "Enter your administrator credentials to continue."
    )
    ttk.Label(frame, text=title, style="Title.TLabel").pack(anchor="w", pady=(0, 4))
    ttk.Label(
        frame, text=subtitle, style="Subtitle.TLabel", wraplength=360,
    ).pack(anchor="w", pady=(0, 20))

    ttk.Label(frame, text="Username", style="Dark.TLabel").pack(anchor="w")
    username = tk.StringVar(value=application)
    username_entry = tk.Entry(
        frame, textvariable=username, bg=entry_bg, fg=text_color,
        insertbackground=text_color, relief="flat", font=("Segoe UI", 11),
        highlightthickness=1, highlightbackground="#475569",
        highlightcolor=accent_color,
    )
    username_entry.pack(fill="x", pady=(4, 16), ipady=6, ipadx=6)
    if setup_required:
        username_entry.configure(
            state="disabled", disabledbackground=entry_bg,
            disabledforeground=text_color,
        )

    ttk.Label(frame, text="Password", style="Dark.TLabel").pack(anchor="w")
    password = tk.StringVar()
    password_entry = tk.Entry(
        frame, textvariable=password, show="*", bg=entry_bg, fg=text_color,
        insertbackground=text_color, relief="flat", font=("Segoe UI", 11),
        highlightthickness=1, highlightbackground="#475569",
        highlightcolor=accent_color,
    )
    password_entry.pack(fill="x", pady=(4, 16 if setup_required else 8), ipady=6, ipadx=6)

    confirmation = tk.StringVar()
    if setup_required:
        ttk.Label(frame, text="Confirm password", style="Dark.TLabel").pack(anchor="w")
        confirmation_entry = tk.Entry(
            frame, textvariable=confirmation, show="*", bg=entry_bg, fg=text_color,
            insertbackground=text_color, relief="flat", font=("Segoe UI", 11),
            highlightthickness=1, highlightbackground="#475569",
            highlightcolor=accent_color,
        )
        confirmation_entry.pack(fill="x", pady=(4, 8), ipady=6, ipadx=6)

    status = tk.StringVar(
        value=(f"Use at least {_MINIMUM_PASSWORD_LENGTH} characters."
               if setup_required else "")
    )
    ttk.Label(
        frame, textvariable=status, style="Subtitle.TLabel", wraplength=360,
    ).pack(anchor="w", pady=(0, 16))

    result = {"authenticated": False}
    limiter = LoginAttemptLimiter()
    callback_ids: set[str] = set()

    def close_dialog() -> None:
        for callback_id in tuple(callback_ids):
            try:
                dialog.after_cancel(callback_id)
            except tk.TclError:
                pass
        callback_ids.clear()
        try:
            dialog.destroy()
        except tk.TclError:
            pass

    def refresh_lockout() -> None:
        callback_ids.clear()
        try:
            if not dialog.winfo_exists():
                return
        except tk.TclError:
            return
        remaining = limiter.remaining_seconds()
        if not remaining:
            login_btn.configure(state="normal")
            status.set("")
            password_entry.focus_set()
            return
        login_btn.configure(state="disabled")
        status.set(f"Too many failed attempts. Try again in {remaining} seconds.")
        callback_id = dialog.after(1000, refresh_lockout)
        callback_ids.add(callback_id)

    def submit() -> None:
        if setup_required:
            if password.get() != confirmation.get():
                status.set("The passwords do not match.")
                password.set("")
                confirmation.set("")
                password_entry.focus_set()
                return
            try:
                create_credential(application, password.get(), stored_path)
            except (CredentialError, OSError) as error:
                status.set(str(error))
                password_entry.focus_set()
                return
            result["authenticated"] = True
            close_dialog()
            return

        remaining = limiter.remaining_seconds()
        if remaining:
            status.set(f"Too many failed attempts. Try again in {remaining} seconds.")
            return
        if db is not None and hasattr(db, "verify_user") and hasattr(db, "list_users") and db.list_users():
            user = db.verify_user(username.get(), password.get())
            if user is not None:
                global LAST_AUTHENTICATED_USER
                LAST_AUTHENTICATED_USER = user
                result["authenticated"] = True
                close_dialog()
                return
            password.set("")
            remaining = limiter.record_failure()
            if remaining:
                refresh_lockout()
            else:
                status.set("Invalid username or password.")
                password_entry.focus_set()
            return
        try:
            authenticated = verify_credential(
                application, username.get(), password.get(), stored_path
            )
        except CredentialError as error:
            password.set("")
            remaining = limiter.record_failure()
            if remaining:
                refresh_lockout()
            else:
                status.set(str(error))
                password_entry.focus_set()
            return
        if authenticated:
            result["authenticated"] = True
            close_dialog()
            return
        password.set("")
        remaining = limiter.record_failure()
        if remaining:
            refresh_lockout()
        else:
            attempts_left = limiter.attempts - limiter.failures
            status.set(
                f"Invalid username or password. {attempts_left} attempt"
                f"{'s' if attempts_left != 1 else ''} remaining."
            )
            password_entry.focus_set()

    buttons = ttk.Frame(frame, style="Dark.TFrame")
    buttons.pack(fill="x", pady=(4, 0))
    login_btn = tk.Button(
        buttons, text="Create password" if setup_required else "Login",
        command=submit, bg=accent_color, fg="#ffffff",
        activebackground=accent_hover, activeforeground="#ffffff",
        relief="flat", font=("Segoe UI", 10, "bold"), padx=16, pady=6,
        cursor="hand2",
    )
    login_btn.pack(side="right", padx=(8, 0))
    tk.Button(
        buttons, text="Exit", command=close_dialog, bg="#334155", fg=text_color,
        activebackground="#475569", activeforeground="#ffffff", relief="flat",
        font=("Segoe UI", 10), padx=16, pady=6, cursor="hand2",
    ).pack(side="right")

    dialog.protocol("WM_DELETE_WINDOW", close_dialog)
    dialog.update_idletasks()
    width = dialog.winfo_reqwidth()
    height = dialog.winfo_reqheight()
    x = (dialog.winfo_screenwidth() - width) // 2
    y = (dialog.winfo_screenheight() - height) // 2
    dialog.geometry(f"{width}x{height}+{x}+{y}")
    dialog.deiconify()
    dialog.lift()
    dialog.focus_force()

    def release_topmost() -> None:
        try:
            if dialog.winfo_exists():
                dialog.attributes("-topmost", False)
        except tk.TclError:
            pass

    callback_ids.add(dialog.after(250, release_topmost))
    password_entry.focus_set()
    dialog.bind("<Return>", lambda _event: submit())
    root.wait_window(dialog)
    return result["authenticated"]
