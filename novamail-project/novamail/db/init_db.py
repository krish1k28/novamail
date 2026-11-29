#!/usr/bin/env python3
"""Initialize and verify the NovaMail SQLite database."""

import json
import os
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = BASE_DIR / "schema.sql"
DB_PATH = BASE_DIR / "novamail.db"


def init_database():
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")

    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())

    # 1. Seed Unified Multi-Account profiles
    accounts = [
        ("acc_nova", "arjun@nova.in", "Arjun Verma", "novamail", "#4f46e5", "NOVA-X25519-9F4A-88C1", "synced", 1),
        ("acc_gmail", "arjun.verma@gmail.com", "Arjun (Personal)", "gmail", "#0ea5e9", "GPG-4096-3B12-E709", "synced", 0),
        ("acc_gentix", "arjun@gentix.science", "Arjun @ Gentix", "imap", "#10b981", "X25519-7D22-A410", "synced", 0),
    ]
    conn.executemany(
        """INSERT INTO accounts (id, email, display_name, provider, avatar_color, public_key_fp, sync_status, is_default)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        accounts,
    )

    # 2. Seed Opinionated Workflow Buckets
    workflows = [
        ("wf_focus", None, "focus", "Focus Inbox", "High-signal human conversations", "#4f46e5", 1),
        ("wf_reply", None, "reply_needed", "Reply Needed", "Actionable messages awaiting your response", "#f59e0b", 2),
        ("wf_waiting", None, "waiting_on", "Waiting On", "Sent items & threads awaiting others", "#8b5cf6", 3),
        ("wf_feed", None, "feed", "Newsletter Feed", "Digests & subscriptions out of your main inbox", "#06b6d4", 4),
        ("wf_paper", None, "paper_trail", "Paper Trail", "Receipts, invoices & automated confirmations", "#64748b", 5),
        ("wf_vault", None, "vault", "Encrypted Vault", "Zero-knowledge & self-destructing messages", "#10b981", 6),
    ]
    conn.executemany(
        """INSERT INTO folders_workflows (id, account_id, slug, name, description, color, sort_order)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        workflows,
    )

    # 3. Seed Triage & Noise Reduction Rules
    rules = [
        ("rule_1", None, "Auto-route Receipts to Paper Trail", "stripe.com", "receipt", "paper_trail", 1, 1),
        ("rule_2", None, "Move Tech Digests to Feed", "substack.com", "weekly", "feed", 1, 1),
        ("rule_3", None, "Flag Security Keys to Vault", "nova.in", "zero-knowledge", "vault", 0, 1),
    ]
    conn.executemany(
        """INSERT INTO triage_rules (id, account_id, rule_name, match_sender_domain, match_subject_keyword, target_workflow, auto_archive, is_enabled)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        rules,
    )

    # 4. Seed Threads & Messages (including Zero-Knowledge & Self-Destructing emails)
    threads = [
        ("thr_1", "acc_nova", "MintBug OS x NovaMail Rust Core — Build Sign-off", "Attached the release benchmark and signing keys for v0.4...", "focus", 1, 1, 1, 0.05, "2026-11-29T18:10:00+05:30"),
        ("thr_2", "acc_nova", "[BURN AFTER READ] Zero-Knowledge Vault Recovery Shard", "Encrypted payload sealed with X25519 + XChaCha20-Poly1305...", "vault", 1, 1, 0, 0.02, "2026-11-29T17:45:00+05:30"),
        ("thr_3", "acc_gentix", "Fixzit API Partnership — Contract Redlines", "Can you review section 4.2 before Monday's sync?", "reply_needed", 1, 0, 0, 0.12, "2026-11-29T16:20:00+05:30"),
        ("thr_4", "acc_gmail", "Cloudflare Pages Deployment Confirmation: nova-in.pages.dev", "Your production deployment succeeded in 11.4s.", "paper_trail", 0, 0, 0, 0.88, "2026-11-29T14:05:00+05:30"),
        ("thr_5", "acc_gmail", "Rust Weekly #572: Zero-Copy Parsers & egui 0.29", "This week: building ultra-fast desktop clients without Electron bloat.", "feed", 0, 0, 0, 0.92, "2026-11-29T11:30:00+05:30"),
        ("thr_6", "acc_nova", "NovaDrive Alpha Schema Proposal", "Sent over the encrypted chunking spec — waiting on Priya's review.", "waiting_on", 0, 0, 0, 0.10, "2026-11-28T20:15:00+05:30"),
    ]
    conn.executemany(
        """INSERT INTO threads (id, account_id, subject, snippet, workflow_bucket, is_unread, is_starred, is_pinned, noise_score, last_message_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        threads,
    )

    messages = [
        (
            "msg_1", "thr_1", "acc_nova", "Rohan Kulkarni", "rohan@gentix.science",
            json.dumps(["arjun@nova.in"]), "[]",
            "Hey Arjun,\n\nWe just benchmarked the Rust desktop build of NovaMail on MintBug OS: cold start is 38ms and idle RAM is 24MB. Zero Electron overhead.\n\nLet's ship the SQLite WAL sync layer before Tuesday's demo.",
            "ciphertext_base64_xchacha20_msg1", "X25519+XChaCha20-Poly1305", 1, None, 0, None, None, 0, "2026-11-29T18:10:00+05:30"
        ),
        (
            "msg_2", "thr_2", "acc_nova", "Nova Security Bot", "vault@nova.in",
            json.dumps(["arjun@nova.in"]), "[]",
            "CONFIDENTIAL SHARD: 9941-KILO-ZETA-0028\n\nThis message and its attached keyfile are zero-knowledge encrypted and armed to self-destruct 30 seconds after first decryption.",
            "U2FsdGVkX1+NOVA_ZK_E2EE_SEALED_PAYLOAD_XCHACHA20", "X25519+XChaCha20-Poly1305", 1, 30, 1, None, None, 0, "2026-11-29T17:45:00+05:30"
        ),
        (
            "msg_3", "thr_3", "acc_gentix", "Meera Nair", "meera@fixzit.io",
            json.dumps(["arjun@gentix.science"]), "[]",
            "Hi Arjun,\n\nPlease check section 4.2 of the Fixzit x Nova integration agreement. We need your sign-off on the data-retention clause (zero server-side plaintext).",
            None, "TLS+PGP", 0, None, 0, None, None, 0, "2026-11-29T16:20:00+05:30"
        ),
        (
            "msg_4", "thr_4", "acc_gmail", "Cloudflare Pages", "noreply@notify.cloudflare.com",
            json.dumps(["arjun.verma@gmail.com"]), "[]",
            "Deployment for nova-in.pages.dev completed successfully. Edge propagation active across 310+ PoPs.",
            None, "TLS", 0, None, 0, "2026-11-29T14:06:00+05:30", None, 0, "2026-11-29T14:05:00+05:30"
        ),
        (
            "msg_5", "thr_5", "acc_gmail", "Rust Weekly", "editors@rustweekly.org",
            json.dumps(["arjun.verma@gmail.com"]), "[]",
            "Top Pick: Why native Rust desktop apps with rusqlite and egui outperform Electron wrappers by 10x on memory and battery.",
            None, "TLS", 0, None, 0, "2026-11-29T11:35:00+05:30", None, 0, "2026-11-29T11:30:00+05:30"
        ),
        (
            "msg_6", "thr_6", "acc_nova", "Arjun Verma", "arjun@nova.in",
            json.dumps(["priya@nova.in"]), "[]",
            "Hi Priya,\n\nSharing the NovaDrive zero-knowledge chunking spec. Let me know once you've reviewed the Merkle tree verification flow.",
            "ciphertext_base64_xchacha20_msg6", "X25519+XChaCha20-Poly1305", 1, None, 0, "2026-11-28T20:15:00+05:30", None, 0, "2026-11-28T20:15:00+05:30"
        ),
    ]
    conn.executemany(
        """INSERT INTO messages (
            id, thread_id, account_id, sender_name, sender_email, recipient_emails, cc_emails,
            body_plaintext, body_ciphertext, encryption_algo, is_encrypted,
            self_destruct_seconds, burn_after_read, first_read_at, expires_at, is_wiped, sent_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        messages,
    )

    attachments = [
        ("att_1", "msg_1", "mintbug_rust_benchmark.pdf", "application/pdf", 248120, "e3b0c44298fc1c149afbf4c8996fb924", 1, None, 0),
        ("att_2", "msg_2", "nova_master_recovery.key", "application/octet-stream", 4096, "9f86d081884c7d659a2feaa0c55ad015", 1, None, 0),
    ]
    conn.executemany(
        """INSERT INTO attachments (id, message_id, filename, mime_type, size_bytes, sha256_hash, is_encrypted, expires_at, is_wiped)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        attachments,
    )

    conn.execute(
        "INSERT INTO audit_log (event_type, target_id, details) VALUES (?, ?, ?)",
        ("DB_INIT", "novamail.db", "Initialized NovaMail SQLite database with 3 accounts, 6 workflow buckets, 3 triage rules, 6 threads, and 2 encrypted attachments."),
    )

    conn.commit()

    # Verify database integrity and counts
    counts = {}
    for table in ["accounts", "folders_workflows", "triage_rules", "threads", "messages", "attachments", "audit_log"]:
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
    conn.close()

    print(f"Database created at: {DB_PATH}")
    print(f"Integrity check: {integrity}")
    print("Row counts:", json.dumps(counts, indent=2))


if __name__ == "__main__":
    init_database()
