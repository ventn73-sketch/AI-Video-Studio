"""Local project-library access control. Does not encrypt disk files."""
from __future__ import annotations
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from http.cookies import SimpleCookie

from .settings import atomic_json

COOKIE = "studio3_library"
PIN = re.compile(r"^[0-9]{6,12}$")


class LibraryPrivacy:
    def __init__(self, home):
        self.file = home / "library-pin.json"
        self.sessions = {}
        self.lock = threading.RLock()
        self.failures = 0
        self.retry_at = 0.0

    def configured(self):
        return self.file.is_file()

    @staticmethod
    def digest(pin, salt):
        return hashlib.pbkdf2_hmac("sha256", pin.encode("ascii"), salt, 600_000)

    def establish(self, pin, setup=False):
        if not isinstance(pin, str) or not PIN.fullmatch(pin):
            raise ValueError("PIN: 6–12 цифр")
        with self.lock:
            if time.monotonic() < self.retry_at:
                raise PermissionError("Слишком много попыток. Подождите 30 секунд.")
            if setup:
                if self.configured():
                    raise ValueError("PIN уже задан")
                salt = secrets.token_bytes(16)
                atomic_json(self.file, {"salt": salt.hex(), "hash": self.digest(pin, salt).hex()})
            else:
                if not self.configured():
                    raise ValueError("Сначала задайте PIN")
                record = json.loads(self.file.read_text(encoding="utf-8"))
                if not hmac.compare_digest(self.digest(pin, bytes.fromhex(record["salt"])), bytes.fromhex(record["hash"])):
                    self.failures += 1
                    if self.failures >= 5:
                        self.retry_at = time.monotonic() + 30
                        self.failures = 0
                    raise PermissionError("Неверный PIN")
            self.failures = 0
            session = secrets.token_urlsafe(32)
            self.sessions = {k:v for k,v in self.sessions.items() if time.monotonic() < v}
            self.sessions[session] = time.monotonic() + 900
            return session

    @staticmethod
    def cookie_value(header):
        try:
            cookies = SimpleCookie()
            cookies.load(header or "")
            return cookies[COOKIE].value if COOKIE in cookies else ""
        except Exception:
            return ""

    def unlocked(self, header):
        with self.lock:
            return time.monotonic() < self.sessions.get(self.cookie_value(header), 0)

    def revoke(self, header):
        with self.lock:
            self.sessions.pop(self.cookie_value(header), None)

    @staticmethod
    def cookie(session):
        return f"{COOKIE}={session}; HttpOnly; SameSite=Strict; Path=/; Max-Age={900 if session else 0}"
