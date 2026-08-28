#!/usr/bin/env python3
"""Local-only LabCompass web companion.

Serves the CRM and exposes explicit, localhost-only preview/send endpoints.
SMTP credentials remain in dispatcher.py's .env loading path and never reach JS.
"""

import argparse
import json
import os
import secrets
import smtplib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import dispatcher

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_TOKEN = secrets.token_urlsafe(24)


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


class LabCompassHandler(SimpleHTTPRequestHandler):
    server_version = "LabCompassLocal/1.0"

    LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    # --- local-only request validation ------------------------------------
    def _host_allowed(self):
        """Pin the Host header so DNS-rebinding cannot reach the API."""
        raw = (self.headers.get("Host") or "").strip().lower()
        if raw.startswith("["):
            host = raw.split("]", 1)[0].lstrip("[")
        else:
            host = raw.rsplit(":", 1)[0] if ":" in raw else raw
        return host in self.LOCAL_HOSTS

    def _origin_allowed(self):
        """Allow same-origin browser requests (or non-browser CLI clients)."""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            parts = urlsplit(origin)
        except ValueError:
            return False
        return parts.hostname in self.LOCAL_HOSTS and (
            parts.port is None or parts.port == self.server.server_port
        )

    def _is_dotfile_path(self):
        """Never serve dotfiles such as .env, regardless of static-handler defaults."""
        path = urlsplit(self.path).path
        return any(segment.startswith(".") for segment in path.split("/"))

    def end_headers(self):
        # No CORS headers on purpose: same-origin pages need none, and any
        # Access-Control-Allow-* would re-open the door to drive-by requests.
        super().end_headers()

    def send_json(self, status, payload):
        body = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return None

    def do_GET(self):
        if not self._host_allowed():
            self.send_json(403, {"ok": False, "error": "Forbidden host header"})
            return
        if self._is_dotfile_path():
            self.send_json(404, {"ok": False, "error": "Not found"})
            return
        if self.path == "/api/health":
            # Deliberately excludes SERVER_TOKEN: the token is injected into
            # index.html at serve-time, never exposed through an API response.
            self.send_json(200, {
                "ok": True,
                "smtp_configured": bool(os.getenv("SENDER_EMAIL") and os.getenv("SENDER_PASSWORD")),
                "port": self.server.server_port,
            })
            return
        if self.path in {"/", "/index.html"}:
            try:
                with open(os.path.join(BASE_DIR, "index.html"), encoding="utf-8") as f:
                    html = f.read()
            except OSError:
                self.send_error(404)
                return
            html = html.replace('"LABCOMPASS_SESSION_TOKEN"', '"' + SERVER_TOKEN + '"')
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self):
        if not self._host_allowed():
            self.send_json(403, {"ok": False, "error": "Forbidden host header"})
            return
        if not self._origin_allowed():
            self.send_json(403, {"ok": False, "error": "Cross-origin requests are not allowed"})
            return
        if self._is_dotfile_path() or self.path not in {"/api/preview", "/api/send"}:
            self.send_json(404, {"ok": False, "error": "Unknown API route"})
            return

        payload = self.read_json()
        if not isinstance(payload, dict):
            self.send_json(400, {"ok": False, "error": "Expected JSON object"})
            return

        if self.path == "/api/preview":
            prof = payload.get("professor") or {}
            variant = payload.get("variant")
            if variant is None:
                variant = dispatcher.variant_index(prof)
            language = payload.get("language")
            purpose = payload.get("purpose", "pfe")
            if purpose == "followup":
                subject, body = dispatcher.format_followup_content(prof, language=language)
                audit = {"word_count": len(body.split()), "issues": []}
            else:
                subject, body = dispatcher.format_email_content(prof, variant, language=language)
                audit = dispatcher.audit_message(prof, variant)
            self.send_json(200, {"ok": True, "subject": subject, "body": body, "audit": audit})
            return

        if self.headers.get("X-LabCompass-Token") != SERVER_TOKEN:
            self.send_json(403, {"ok": False, "error": "Invalid or missing X-LabCompass-Token header"})
            return
        if payload.get("confirm_send") is not True:
            self.send_json(400, {"ok": False, "error": "Explicit confirm_send=true is required"})
            return

        sender = os.getenv("SENDER_EMAIL")
        password = os.getenv("SENDER_PASSWORD")
        prof = payload.get("professor") or {}
        recipient = (prof.get("email") or payload.get("recipient") or "").strip()
        subject = (payload.get("subject") or "").strip()
        body = payload.get("body") or ""
        if not sender or not password:
            self.send_json(503, {"ok": False, "error": "SMTP credentials are not configured"})
            return
        if not recipient or "@" not in recipient or not subject or not body:
            self.send_json(400, {"ok": False, "error": "Recipient, subject, and body are required"})
            return
        # connection-quality gate: generic fallback wording never dispatches
        block_reason = dispatcher.get_dispatch_block_reason(prof, body=body)
        if block_reason:
            self.send_json(409, {"ok": False, "error": block_reason})
            return

        cv_path = payload.get("cv") or dispatcher.CV_DEFAULT_PATH
        toefl_path = payload.get("toefl") if payload.get("attach_toefl") else None
        try:
            with smtplib.SMTP(dispatcher.SMTP_SERVER, dispatcher.SMTP_PORT, timeout=30) as server:
                server.starttls()
                server.login(sender, password)
                dispatcher.send_single_email(server, sender, recipient, subject, body, cv_path, toefl_path)
            if prof.get("id") is not None:
                dispatcher.record_sent_email(prof, sender)
            self.send_json(200, {"ok": True, "recipient": recipient, "message": "Email sent and CRM state updated"})
        except Exception as exc:
            self.send_json(502, {"ok": False, "error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description="Serve LabCompass locally with optional SMTP send API")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: localhost only)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port (default: 8765)")
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit("Refusing to bind outside localhost; SMTP credentials must stay local.")
    server = ThreadingHTTPServer((args.host, args.port), LabCompassHandler)
    print(f"LabCompass running at http://{args.host}:{args.port}/index.html")
    print("SMTP send API is local-only and requires an explicit browser confirmation.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping LabCompass.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
