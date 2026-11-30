#!/usr/bin/env python3
import json
import os
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "db" / "novamail.db"
HTML_PATH = BASE_DIR / "index.html" if (BASE_DIR / "index.html").exists() else BASE_DIR / "web" / "novamail.html"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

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
            self._send_json(200, {"status": "ok"})
            return
        self.send_error(404, "Not found")

    def do_POST(self):
        if self.path == "/api/state":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode("utf-8")
            save_snapshot(raw)
            self._send_json(200, {"ok": True})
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
