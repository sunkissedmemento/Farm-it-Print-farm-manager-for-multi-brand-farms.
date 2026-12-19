"""Single-operator authentication for HTTP, static assets and WebSocket upgrades."""
import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import os
import secrets
import time
from http.cookies import SimpleCookie, CookieError
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from . import security_files

COOKIE = "farmit_session"
TTL = 8 * 60 * 60
ITERATIONS = 600_000


def password_record(password):
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "hash": hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt, ITERATIONS).hex()}


class Auth:
    def __init__(self):
        self.user = os.environ.get("FARMIT_ADMIN_USER", "admin")
        self.signing = secrets.token_bytes(32)
        password = os.environ.get("FARMIT_ADMIN_PASSWORD")
        path = security_files.directory() / "auth.json"
        if password is not None:
            if len(password) < 12:
                raise RuntimeError("FARMIT_ADMIN_PASSWORD must contain at least 12 characters")
            self.record = password_record(password)
        else:
            if not path.exists():
                password = secrets.token_urlsafe(24)
                record = password_record(password)
                try:
                    security_files.create_private(path, json.dumps(record).encode())
                    print("Farm-it first-run login: username=" + self.user +
                          " password=" + password + " (keep private)", flush=True)
                except FileExistsError:
                    pass
            self.record = json.loads(path.read_text(encoding="utf-8"))
        # Fail at startup if the stored record is malformed.
        salt = bytes.fromhex(self.record["salt"])
        digest = bytes.fromhex(self.record["hash"])
        if len(salt) != 16 or len(digest) != 32:
            raise RuntimeError("Invalid Farm-it authentication record")

    def basic(self, header):
        try:
            method, encoded = header.split(" ", 1)
            if method.lower() != "basic" or len(encoded) > 4096:
                return False
            user, password = base64.b64decode(encoded, validate=True).decode("utf-8").split(":", 1)
            if not hmac.compare_digest(user.encode(), self.user.encode()):
                return False
            calculated = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                             bytes.fromhex(self.record["salt"]), ITERATIONS)
            return hmac.compare_digest(calculated, bytes.fromhex(self.record["hash"]))
        except (ValueError, UnicodeError, binascii.Error):
            return False

    def token(self):
        value = str(int(time.time()) + TTL) + "." + secrets.token_hex(16)
        return value + "." + hmac.new(self.signing, value.encode(), hashlib.sha256).hexdigest()

    def session(self, header):
        try:
            cookies = SimpleCookie()
            cookies.load(header)
            value, sig = cookies[COOKIE].value.rsplit(".", 1)
            return (int(value.split(".")[0]) >= time.time()
                    and hmac.compare_digest(sig, hmac.new(
                        self.signing, value.encode(), hashlib.sha256).hexdigest()))
        except (KeyError, ValueError, CookieError, TypeError):
            return False


def same_origin(scope, headers):
    origin = headers.get("origin")
    if not origin:
        return headers.get("sec-fetch-site") != "cross-site"
    try:
        scheme = {"ws": "http", "wss": "https"}.get(scope["scheme"], scope["scheme"])
        parsed = urlsplit(origin)
        return (parsed.scheme == scheme and parsed.netloc.lower() == headers.get("host", "").lower()
                and not parsed.path and not parsed.query and not parsed.fragment)
    except ValueError:
        return False


class FarmAuthMiddleware:
    def __init__(self, app, auth):
        self.app = app
        self.auth = auth
        self.hash_slots = asyncio.Semaphore(4)

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        if (kind == "websocket" or scope.get("method") not in ("GET", "HEAD", "OPTIONS")) and not same_origin(scope, headers):
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await PlainTextResponse("Cross-origin request rejected", 403)(scope, receive, send)
        valid = self.auth.session(headers.get("cookie", ""))
        if not valid and headers.get("authorization"):
            async with self.hash_slots:
                valid_basic = await asyncio.to_thread(self.auth.basic, headers["authorization"])
        else:
            valid_basic = False
        if not (valid or valid_basic):
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await PlainTextResponse("Authentication required", 401, headers={
                "WWW-Authenticate": 'Basic realm="Farm-it", charset="UTF-8"',
                "Cache-Control": "no-store"})(scope, receive, send)

        async def authenticated_send(message):
            if message["type"] == "http.response.start":
                # Prevent cached sensitive responses and create a short-lived browser session.
                response_headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                response_headers.append((b"cache-control", b"no-store"))
                if valid_basic:
                    cookie = f"{COOKIE}={self.auth.token()}; Path=/; HttpOnly; SameSite=Strict; Max-Age={TTL}"
                    if scope.get("scheme") == "https":
                        cookie += "; Secure"
                    response_headers.append((b"set-cookie", cookie.encode("ascii")))
                message = {**message, "headers": response_headers}
            await send(message)

        return await self.app(scope, receive, authenticated_send)
