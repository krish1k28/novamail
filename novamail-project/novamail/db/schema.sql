-- NovaMail SQLite Database Schema
-- Zero-Knowledge Encrypted, Workflow-Driven Multi-Account Email Client
-- Compatible with Web Export & Native Rust Desktop (rusqlite)

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('novamail', 'gmail', 'imap', 'proton_bridge')),
    avatar_color TEXT NOT NULL DEFAULT '#6366f1',
    public_key_fp TEXT NOT NULL,
    sync_status TEXT NOT NULL DEFAULT 'synced',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS folders_workflows (
    id TEXT PRIMARY KEY,
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#6366f1',
    sort_order INTEGER NOT NULL DEFAULT 0,
    UNIQUE(account_id, slug)
);

CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    snippet TEXT NOT NULL DEFAULT '',
    workflow_bucket TEXT NOT NULL CHECK (
        workflow_bucket IN ('focus', 'reply_needed', 'waiting_on', 'feed', 'paper_trail', 'vault', 'sent', 'trash')
    ),
    is_unread INTEGER NOT NULL DEFAULT 1,
    is_starred INTEGER NOT NULL DEFAULT 0,
    is_pinned INTEGER NOT NULL DEFAULT 0,
    noise_score REAL NOT NULL DEFAULT 0.0, -- 0.0 (critical human) to 1.0 (automated noise)
    last_message_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    sender_name TEXT NOT NULL,
    sender_email TEXT NOT NULL,
    recipient_emails TEXT NOT NULL, -- JSON array
    cc_emails TEXT NOT NULL DEFAULT '[]',
    body_plaintext TEXT, -- NULL when zero-knowledge sealed or wiped
    body_ciphertext TEXT, -- Base64 XChaCha20-Poly1305 payload
    encryption_algo TEXT NOT NULL DEFAULT 'X25519+XChaCha20-Poly1305',
    is_encrypted INTEGER NOT NULL DEFAULT 1,
    self_destruct_seconds INTEGER, -- NULL = persistent, >0 = TTL after first read
    burn_after_read INTEGER NOT NULL DEFAULT 0,
    first_read_at TEXT,
    expires_at TEXT,
    is_wiped INTEGER NOT NULL DEFAULT 0,
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256_hash TEXT NOT NULL,
    is_encrypted INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT,
    is_wiped INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS triage_rules (
    id TEXT PRIMARY KEY,
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    rule_name TEXT NOT NULL,
    match_sender_domain TEXT,
    match_subject_keyword TEXT,
    target_workflow TEXT NOT NULL CHECK (
        target_workflow IN ('focus', 'reply_needed', 'waiting_on', 'feed', 'paper_trail', 'vault', 'trash')
    ),
    auto_archive INTEGER NOT NULL DEFAULT 0,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('DB_INIT', 'E2EE_DECRYPT', 'SELF_DESTRUCT_ARMED', 'SELF_DESTRUCT_WIPED', 'TRIAGE_APPLIED', 'ACCOUNT_ADDED')
    ),
    target_id TEXT NOT NULL,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Indexes for fast Gmail-like inbox rendering and self-destruct reaper queries
CREATE INDEX IF NOT EXISTS idx_threads_workflow ON threads(workflow_bucket, last_message_at DESC);
CREATE INDEX IF NOT EXISTS idx_threads_account ON threads(account_id, workflow_bucket);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, sent_at ASC);
CREATE INDEX IF NOT EXISTS idx_messages_expiry ON messages(expires_at) WHERE is_wiped = 0 AND expires_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_attachments_msg ON attachments(message_id);
