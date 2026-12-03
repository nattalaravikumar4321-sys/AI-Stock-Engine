"""Loopback-only Kite session login. Callback URLs and tokens are never logged."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic
from urllib.parse import urlparse

from dotenv import load_dotenv
from flask import Flask, make_response, redirect, request
from kiteconnect import KiteConnect

BASE_DIR = Path(__file__).resolve().parent


def create_app(kite=None, secret=None, token_file=None):
    load_dotenv(BASE_DIR / ".env")
    secret = secret or os.getenv("KITE_API_SECRET")
    if kite is None:
        key = os.getenv("KITE_API_KEY")
        if not key or not secret:
            raise RuntimeError("Set KITE_API_KEY and KITE_API_SECRET in your local .env; never share them.")
        kite = KiteConnect(api_key=key, timeout=12)
    app = Flask(__name__)
    app.config.update(SECRET_KEY=token_urlsafe(32), MAX_CONTENT_LENGTH=4096)
    token_path = Path(token_file or BASE_DIR / ".access_token")
    nonces = {}

    @app.before_request
    def local_only():
        if request.remote_addr not in ("127.0.0.1", "::1") or request.host.split(":")[0] not in (
            "localhost",
            "127.0.0.1",
        ):
            return "Local loopback requests only.", 403

    @app.get("/login")
    def login():
        nonce = token_urlsafe(32)
        expired = [key for key, created in nonces.items() if monotonic() - created > 600]
        for key in expired:
            nonces.pop(key, None)
        nonces[nonce] = monotonic()
        response = make_response(redirect(kite.login_url()))
        response.set_cookie(
            "login_nonce", nonce, httponly=True, samesite="Lax", secure=request.is_secure, max_age=600
        )
        return response

    @app.get("/")
    def callback():
        request_token = request.args.get("request_token")
        if not request_token:
            return '<h2>AI Stock Engine local login</h2><a href="/login">Login with Zerodha</a>'
        nonce = request.cookies.get("login_nonce")
        if (
            nonce not in nonces
            or monotonic() - nonces.get(nonce, 0) > 600
            or request.args.get("status") != "success"
        ):
            return "Login expired or unsuccessful. Start again at /login.", 400
        nonces.pop(nonce, None)
        try:
            result = kite.generate_session(request_token, api_secret=secret)
            value = result["access_token"]
            kite.set_access_token(value)
            if not kite.profile():
                raise ValueError("Empty profile")
            temp = token_path.with_suffix(".tmp")
            temp.write_text(value, encoding="utf-8")
            temp.chmod(0o600)
            temp.replace(token_path)
            response = make_response(
                'Authentication verified and saved locally. <a href="http://127.0.0.1:8502">Open AI Stock Engine dashboard</a>. Automatic mode will detect the saved login shortly.'
            )
            response.delete_cookie("login_nonce")
            return response
        except Exception:
            return "Authentication failed. Restart /login and verify local app configuration.", 400

    return app


def main():
    from werkzeug.serving import WSGIRequestHandler

    class NoURLLogging(WSGIRequestHandler):
        def log_request(self, *args, **kwargs):
            pass

    load_dotenv(BASE_DIR / ".env")
    url = os.getenv("KITE_REDIRECT_URL", "https://localhost:7180/")
    parsed = urlparse(url)
    if (
        parsed.hostname not in ("localhost", "127.0.0.1")
        or parsed.port != 7180
        or parsed.path != "/"
        or parsed.query
    ):
        raise RuntimeError("KITE_REDIRECT_URL must use localhost or 127.0.0.1, port 7180, path /.")
    cert, key = BASE_DIR / "certs/localhost+1.pem", BASE_DIR / "certs/localhost+1-key.pem"
    ssl = None
    if parsed.scheme == "https":
        ssl = (str(cert), str(key)) if cert.exists() and key.exists() else "adhoc"
    elif parsed.scheme != "http":
        raise RuntimeError("Loopback callback must be http or https")
    logging.getLogger("werkzeug").setLevel(logging.CRITICAL)
    print(
        "Open the local /login path using the callback scheme and host configured in .env. Keep the matching redirect in your Kite app settings."
    )
    create_app().run(host="127.0.0.1", port=7180, ssl_context=ssl, debug=False, request_handler=NoURLLogging)


if __name__ == "__main__":
    main()
