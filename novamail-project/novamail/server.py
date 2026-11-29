#!/usr/bin/env python3
"""
NovaMail Local SQLite Backend Server (Zero external dependencies)
Serves the NovaMail Web UI and persists all users, accounts, threads, messages,
triage rules, and audit logs directly to db/novamail.db on disk.

Usage:
  python3 db/init_db.py
  python3 server.py
Then open http://127.0.0.1:8080 in your browser.
"""

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "db" / "novamail.db"
HTML_PATH = BASE_DIR / "web" / "novamail.html"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def ensure_users_table():
    with get_conn() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS kv_snapshot (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )"""
        )
        conn.commit()


class NovaMailHandler(BaseHTTPRequestHandler):
    def _send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/" or self.path == "/novamail.html":
            if not HTML_PATH.exists():
                self.send_error(404, "web/novamail.html not found")
                return
            data = HTML_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path == "/api/state":
            with get_conn() as conn:
                row = conn.execute(
                    "SELECT value FROM kv_snapshot WHERE key = 'novamail_db_permanent'"
                ).fetchone()
            if row:
                self._send_json(200, json.loads(row["value"]))
            else:
                self._send_json(200, {"empty": True})
            return

        self.send_error(404, "Not found")

    def do_POST(self):
        if self.path == "/api/state":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode("utf-8")
            data = json.loads(raw)
            with get_conn() as conn:
                conn.execute(
                    """INSERT INTO kv_snapshot (key, value, updated_at)
                       VALUES ('novamail_db_permanent', ?, datetime('now'))
                       ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')""",
                    (raw,),
                )
                for u in data.get("users", []):
                    conn.execute(
                        """INSERT INTO users (id, name, username, password)
                           VALUES (?, ?, ?, ?)
                           ON CONFLICT(id) DO UPDATE SET name=excluded.name, username=excluded.username""",
                        (u["id"], u["name"], u["username"], u["password"]),
                    )
                conn.commit()
            self._send_json(200, {"ok": True, "db": str(DB_PATH)})
            return

        self.send_error(404, "Not found")


if __name__ == "__main__":
    ensure_users_table()
    server = HTTPServer(("127.0.0.1", 8080), NovaMailHandler)
    print(f"NovaMail SQLite Server running at http://127.0.0.1:8080 (DB: {DB_PATH})")
    server.serve_forever()
