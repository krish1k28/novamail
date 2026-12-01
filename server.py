#!/usr/bin/env python3
"""
NovaMail Unified Backend Server (Aiven PostgreSQL + SQLite + GAS / Resend / Brevo + IMAP Plus-Routing)
"""

import email
import imaplib
import json
import os
import smtplib
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from email.header import decode_header
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "db" / "novamail.db"
HTML_PATH = BASE_DIR / "index.html" if (BASE_DIR / "index.html").exists() else BASE_DIR / "web" / "novamail.html"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

GAS_WEBHOOK_URL = os.environ.get("GAS_WEBHOOK_URL", "").strip()
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
RESEND_FROM = os.environ.get("RESEND_FROM", "NovaMail <onboarding@resend.dev>").strip()

BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "").strip()
BREVO_FROM = os.environ.get("BREVO_FROM", "").strip()

SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASS = os.environ.get("SMTP_PASS", "").strip()

IMAP_HOST = os.environ.get("IMAP_HOST", "").strip()
IMAP_PORT = int(os.environ.get("IMAP_PORT", "993"))
IMAP_USER = os.environ.get("IMAP_USER", "").strip()
IMAP_PASS = os.environ.get("IMAP_PASS", "").strip()

pg_driver = None
if DATABASE_URL:
    try:
        import psycopg
        pg_driver = "psycopg3"
    except ImportError:
        import psycopg2
        pg_driver = "psycopg2"


def pg_connect():
    return psycopg.connect(DATABASE_URL) if pg_driver == "psycopg3" else psycopg2.connect(DATABASE_URL)


def init_storage():
    if DATABASE_URL:
        print(f"Connecting to Aiven PostgreSQL ({pg_driver})...", flush=True)
        with pg_connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """CREATE TABLE IF NOT EXISTS users (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL UNIQUE,
                        password TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )"""
                )
                cur.execute(
                    """CREATE TABLE IF NOT EXISTS kv_snapshot (
                        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )"""
                )
            conn.commit()
    else:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL UNIQUE,
                    password TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now'))
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS kv_snapshot (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                )"""
            )
            conn.commit()


def load_snapshot():
    if DATABASE_URL:
        with pg_connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT value FROM kv_snapshot WHERE key = %s", ("novamail_db_permanent",))
                row = cur.fetchone()
                return json.loads(row[0]) if row else {"empty": True}
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT value FROM kv_snapshot WHERE key = 'novamail_db_permanent'").fetchone()
        return json.loads(row[0]) if row else {"empty": True}


def save_snapshot(raw_json):
    data = json.loads(raw_json)
    if DATABASE_URL:
        with pg_connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO kv_snapshot (key, value, updated_at) VALUES (%s, %s, NOW())
                       ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()""",
                    ("novamail_db_permanent", raw_json),
                )
                for u in data.get("users", []):
                    cur.execute(
                        """INSERT INTO users (id, name, username, password) VALUES (%s, %s, %s, %s)
                           ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, username = EXCLUDED.username""",
                        (u["id"], u["name"], u["username"], u["password"]),
                    )
            conn.commit()
    else:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(
                """INSERT INTO kv_snapshot (key, value, updated_at) VALUES ('novamail_db_permanent', ?, datetime('now'))
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now')""",
                (raw_json,),
            )
            for u in data.get("users", []):
                conn.execute(
                    """INSERT INTO users (id, name, username, password) VALUES (?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET name = excluded.name, username = excluded.username""",
                    (u["id"], u["name"], u["username"], u["password"]),
                )
            conn.commit()


def make_plus_reply_to(from_email):
    base = IMAP_USER or SMTP_USER
    if "@" in base and "@" in from_email:
        local, domain = base.split("@", 1)
        local = local.split("+", 1)[0]
        handle = from_email.split("@", 1)[0]
        return f"{local}+{handle}@{domain}"
    return from_email


def resolve_target_account_from_to(to_header, snap, fallback_account_id):
    _, addr = email.utils.parseaddr(to_header or "")
    addr = (addr or to_header or "").strip().lower()
    accounts = snap.get("accounts", [])
    direct = next((a["id"] for a in accounts if a["email"].lower() == addr), None)
    if direct:
        return direct
    if "+" in addr and "@" in addr:
        tag = addr.split("@", 1)[0].split("+", 1)[1]
        tagged = next((a["id"] for a in accounts if a["email"].lower().startswith(f"{tag}@")), None)
        if tagged:
            return tagged
    return fallback_account_id


def send_via_gas(from_name, from_email, to_email, subject, body_text):
    payload = json.dumps({
        "to": to_email,
        "subject": subject,
        "body": body_text,
        "replyTo": make_plus_reply_to(from_email),
        "senderName": from_name,
    }).encode("utf-8")
    req = urllib.request.Request(
        GAS_WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status in (200, 201, 302), "Sent via Google Apps Script"


def send_via_resend(from_email, to_email, subject, body_text):
    payload = json.dumps({
        "from": RESEND_FROM,
        "to": [to_email],
        "reply_to": make_plus_reply_to(from_email),
        "subject": subject,
        "text": body_text,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "NovaMail/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status in (200, 201), "Sent via Resend HTTPS API"


def send_via_brevo(from_name, from_email, to_email, subject, body_text):
    sender_email = BREVO_FROM or SMTP_USER
    if not sender_email:
        return False, "Set BREVO_FROM (your verified Brevo sender email) in Render."
    payload = json.dumps({
        "sender": {"name": from_name, "email": sender_email},
        "to": [{"email": to_email}],
        "replyTo": {"email": make_plus_reply_to(from_email)},
        "subject": subject,
        "textContent": body_text,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=payload,
        headers={
            "api-key": BREVO_API_KEY,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status in (200, 201, 202), "Sent via Brevo HTTPS API"


def send_external_email(from_name, from_email, to_email, subject, body_text):
    if GAS_WEBHOOK_URL:
        return send_via_gas(from_name, from_email, to_email, subject, body_text)
    if RESEND_API_KEY:
        return send_via_resend(from_email, to_email, subject, body_text)
    if BREVO_API_KEY:
        return send_via_brevo(from_name, from_email, to_email, subject, body_text)
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS):
        return False, "Set GAS_WEBHOOK_URL, RESEND_API_KEY, or BREVO_API_KEY in Render (SMTP ports are blocked on Render Free)."
    msg = EmailMessage()
    msg["From"] = f"{from_name} <{SMTP_USER}>"
    msg["Reply-To"] = make_plus_reply_to(from_email)
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)

    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15) as server:
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
    return True, "Sent via SMTP"


def _decode_mime(val):
    if not val:
        return ""
    out = []
    for text, enc in decode_header(val):
        out.append(text.decode(enc or "utf-8", errors="replace") if isinstance(text, bytes) else text)
    return "".join(out)


def _extract_body(msg):
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return "(No plain-text body)"


def sync_imap_into_account(target_account_id):
    if not (IMAP_HOST and IMAP_USER and IMAP_PASS):
        return False, "IMAP not configured (set IMAP_HOST, IMAP_USER, IMAP_PASS in Render).", 0
    snap = load_snapshot()
    if snap.get("empty"):
        return False, "Database is empty.", 0

    existing_ext_ids = {m.get("external_id") for m in snap.get("messages", []) if m.get("external_id")}
    imported = 0

    with imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT) as mail:
        mail.login(IMAP_USER, IMAP_PASS)
        mail.select("INBOX")
        _, data = mail.search(None, "ALL")
        for num in reversed(data[0].split()[-10:]):
            _, msg_data = mail.fetch(num, "(RFC822)")
            parsed = email.message_from_bytes(msg_data[0][1])
            ext_id = parsed.get("Message-ID") or f"imap_{num.decode()}"
            if ext_id in existing_ext_ids:
                continue

            subj = _decode_mime(parsed.get("Subject")) or "(No Subject)"
            sender_name, sender_email = email.utils.parseaddr(_decode_mime(parsed.get("From")))
            sender_name = sender_name or sender_email or "External Sender"
            to_hdr = _decode_mime(parsed.get("To") or parsed.get("X-Original-To") or parsed.get("Delivered-To") or IMAP_USER)
            routed_acc_id = resolve_target_account_from_to(to_hdr, snap, target_account_id)
            routed_acc = next((a for a in snap.get("accounts", []) if a["id"] == routed_acc_id), None)
            routed_email = routed_acc["email"] if routed_acc else IMAP_USER
            body = _extract_body(parsed).strip()

            ts = int(time.time() * 1000) + imported
            tid = f"thr_imap_{ts}"
            mid = f"msg_imap_{ts}"
            snap.setdefault("threads", []).insert(0, {
                "id": tid, "account_id": routed_acc_id, "subject": subj,
                "snippet": body[:72], "workflow_bucket": "focus",
                "is_unread": True, "is_starred": False, "noise_score": 0.1, "last_message_at": "External"
            })
            snap.setdefault("messages", []).append({
                "id": mid, "thread_id": tid, "account_id": routed_acc_id,
                "external_id": ext_id,
                "sender_name": sender_name, "sender_email": sender_email, "recipient_email": routed_email,
                "body_plaintext": body, "body_ciphertext": None,
                "encryption_algo": "TLS (External IMAP)", "is_encrypted": False,
                "self_destruct_seconds": None, "burn_after_read": False, "is_sealed": False,
                "remaining_seconds": None, "is_wiped": False, "sent_at": "External Inbox", "attachments": []
            })
            existing_ext_ids.add(ext_id)
            imported += 1

    if imported > 0:
        save_snapshot(json.dumps(snap))
    return True, f"Synced {imported} new email(s) from {IMAP_USER}", imported


class NovaMailHandler(BaseHTTPRequestHandler):
    def _send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html", "/novamail.html"):
            if not HTML_PATH.exists():
                self.send_error(404, "index.html not found")
                return
            data = HTML_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/api/state":
            self._send_json(200, load_snapshot())
            return
        if self.path == "/health":
            self._send_json(200, {
                "status": "ok",
                "https_email_api": "gas" if GAS_WEBHOOK_URL else ("resend" if RESEND_API_KEY else ("brevo" if BREVO_API_KEY else None)),
                "smtp_configured": bool(SMTP_HOST and SMTP_USER and SMTP_PASS),
                "imap_configured": bool(IMAP_HOST and IMAP_USER and IMAP_PASS),
            })
            return
        self.send_error(404, "Not found")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        if self.path == "/api/state":
            save_snapshot(raw)
            self._send_json(200, {"ok": True})
            return

        if self.path == "/api/send_external":
            payload = json.loads(raw)
            try:
                ok, info = send_external_email(
                    payload.get("from_name", "NovaMail User"),
                    payload.get("from_email", SMTP_USER or BREVO_FROM),
                    payload["to"],
                    payload["subject"],
                    payload["body"],
                )
                self._send_json(200 if ok else 400, {"ok": ok, "message": info})
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                self._send_json(500, {"ok": False, "message": f"HTTP {exc.code}: {err_body}"})
            except Exception as exc:
                self._send_json(500, {"ok": False, "message": str(exc)})
            return

        if self.path == "/api/sync_imap":
            payload = json.loads(raw)
            try:
                ok, info, count = sync_imap_into_account(payload["account_id"])
                self._send_json(200 if ok else 400, {"ok": ok, "message": info, "imported": count})
            except Exception as exc:
                self._send_json(500, {"ok": False, "message": str(exc)})
            return

        if self.path == "/api/inbound":
            payload = json.loads(raw)
            to_email = payload.get("to", "").strip().lower()
            snap = load_snapshot()
            acc = next((a for a in snap.get("accounts", []) if a["email"].lower() == to_email), None)
            if not acc:
                self._send_json(404, {"ok": False, "message": f"No account for {to_email}"})
                return
            ts = int(time.time() * 1000)
            tid = f"thr_in_{ts}"
            mid = f"msg_in_{ts}"
            body = payload.get("text", "")
            snap.setdefault("threads", []).insert(0, {
                "id": tid, "account_id": acc["id"], "subject": payload.get("subject", "(No Subject)"),
                "snippet": body[:72], "workflow_bucket": "focus",
                "is_unread": True, "is_starred": False, "noise_score": 0.1, "last_message_at": "Just now"
            })
            snap.setdefault("messages", []).append({
                "id": mid, "thread_id": tid, "account_id": acc["id"],
                "sender_name": payload.get("from_name", payload.get("from", "External")),
                "sender_email": payload.get("from", "external@unknown"), "recipient_email": to_email,
                "body_plaintext": body, "body_ciphertext": None,
                "encryption_algo": "TLS (Inbound Webhook)", "is_encrypted": False,
                "self_destruct_seconds": None, "burn_after_read": False, "is_sealed": False,
                "remaining_seconds": None, "is_wiped": False, "sent_at": "Just now", "attachments": []
            })
            save_snapshot(json.dumps(snap))
            self._send_json(200, {"ok": True, "thread_id": tid})
            return

        self.send_error(404, "Not found")


if __name__ == "__main__":
    try:
        init_storage()
        port = int(os.environ.get("PORT", 8080))
        server = HTTPServer(("0.0.0.0", port), NovaMailHandler)
        print(f"NovaMail running on http://0.0.0.0:{port} | Engine: {'Aiven' if DATABASE_URL else 'SQLite'}", flush=True)
        server.serve_forever()
    except Exception as exc:
        print(f"FATAL ERROR: {exc}", flush=True)
        sys.exit(1)
