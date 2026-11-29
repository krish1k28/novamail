use chrono::Utc;
use rusqlite::{params, Connection, Result};

#[derive(Clone, Debug)]
pub struct Account {
    pub id: String,
    pub email: String,
    pub display_name: String,
    pub provider: String,
    pub avatar_color: String,
    pub public_key_fp: String,
}

#[derive(Clone, Debug)]
pub struct ThreadSummary {
    pub id: String,
    pub account_id: String,
    pub subject: String,
    pub snippet: String,
    pub workflow_bucket: String,
    pub is_unread: bool,
    pub is_starred: bool,
    pub noise_score: f64,
    pub last_message_at: String,
}

#[derive(Clone, Debug)]
pub struct MessageRecord {
    pub id: String,
    pub thread_id: String,
    pub sender_name: String,
    pub sender_email: String,
    pub body_plaintext: Option<String>,
    pub body_ciphertext: Option<String>,
    pub encryption_algo: String,
    pub is_encrypted: bool,
    pub self_destruct_seconds: Option<i64>,
    pub burn_after_read: bool,
    pub expires_at: Option<String>,
    pub is_wiped: bool,
    pub sent_at: String,
}

pub struct NovaDb {
    conn: Connection,
}

impl NovaDb {
    pub fn open(path: &str) -> Result<Self> {
        let conn = Connection::open(path)?;
        conn.execute_batch("PRAGMA foreign_keys = ON; PRAGMA journal_mode = WAL;")?;
        Ok(Self { conn })
    }

    pub fn list_accounts(&self) -> Result<Vec<Account>> {
        let mut stmt = self.conn.prepare(
            "SELECT id, email, display_name, provider, avatar_color, public_key_fp FROM accounts ORDER BY is_default DESC, email ASC",
        )?;
        let rows = stmt.query_map([], |row| {
            Ok(Account {
                id: row.get(0)?,
                email: row.get(1)?,
                display_name: row.get(2)?,
                provider: row.get(3)?,
                avatar_color: row.get(4)?,
                public_key_fp: row.get(5)?,
            })
        })?;
        rows.collect()
    }

    pub fn list_threads(&self, workflow: Option<&str>, account_id: Option<&str>) -> Result<Vec<ThreadSummary>> {
        let mut sql = String::from(
            "SELECT id, account_id, subject, snippet, workflow_bucket, is_unread, is_starred, noise_score, last_message_at FROM threads WHERE 1=1",
        );
        if let Some(wf) = workflow {
            sql.push_str(&format!(" AND workflow_bucket = '{}'", wf.replace('\'', "''")));
        }
        if let Some(acc) = account_id {
            sql.push_str(&format!(" AND account_id = '{}'", acc.replace('\'', "''")));
        }
        sql.push_str(" ORDER BY is_pinned DESC, last_message_at DESC");

        let mut stmt = self.conn.prepare(&sql)?;
        let rows = stmt.query_map([], |row| {
            Ok(ThreadSummary {
                id: row.get(0)?,
                account_id: row.get(1)?,
                subject: row.get(2)?,
                snippet: row.get(3)?,
                workflow_bucket: row.get(4)?,
                is_unread: row.get::<_, i64>(5)? != 0,
                is_starred: row.get::<_, i64>(6)? != 0,
                noise_score: row.get(7)?,
                last_message_at: row.get(8)?,
            })
        })?;
        rows.collect()
    }

    pub fn list_messages(&self, thread_id: &str) -> Result<Vec<MessageRecord>> {
        let mut stmt = self.conn.prepare(
            "SELECT id, thread_id, sender_name, sender_email, body_plaintext, body_ciphertext, encryption_algo, is_encrypted, self_destruct_seconds, burn_after_read, expires_at, is_wiped, sent_at
             FROM messages WHERE thread_id = ?1 ORDER BY sent_at ASC",
        )?;
        let rows = stmt.query_map(params![thread_id], |row| {
            Ok(MessageRecord {
                id: row.get(0)?,
                thread_id: row.get(1)?,
                sender_name: row.get(2)?,
                sender_email: row.get(3)?,
                body_plaintext: row.get(4)?,
                body_ciphertext: row.get(5)?,
                encryption_algo: row.get(6)?,
                is_encrypted: row.get::<_, i64>(7)? != 0,
                self_destruct_seconds: row.get(8)?,
                burn_after_read: row.get::<_, i64>(9)? != 0,
                expires_at: row.get(10)?,
                is_wiped: row.get::<_, i64>(11)? != 0,
                sent_at: row.get(12)?,
            })
        })?;
        rows.collect()
    }

    pub fn move_thread_workflow(&self, thread_id: &str, workflow_bucket: &str) -> Result<()> {
        self.conn.execute(
            "UPDATE threads SET workflow_bucket = ?1, is_unread = 0 WHERE id = ?2",
            params![workflow_bucket, thread_id],
        )?;
        self.conn.execute(
            "INSERT INTO audit_log (event_type, target_id, details) VALUES ('TRIAGE_APPLIED', ?1, ?2)",
            params![thread_id, format!("Moved thread to workflow bucket: {}", workflow_bucket)],
        )?;
        Ok(())
    }

    pub fn reap_expired_messages(&self) -> Result<usize> {
        let now = Utc::now().to_rfc3339();
        let wiped_count = self.conn.execute(
            "UPDATE messages
             SET body_plaintext = NULL, body_ciphertext = NULL, is_wiped = 1
             WHERE is_wiped = 0 AND expires_at IS NOT NULL AND expires_at <= ?1",
            params![now],
        )?;
        if wiped_count > 0 {
            self.conn.execute(
                "UPDATE attachments
                 SET is_wiped = 1
                 WHERE is_wiped = 0 AND message_id IN (SELECT id FROM messages WHERE is_wiped = 1)",
                [],
            )?;
            self.conn.execute(
                "INSERT INTO audit_log (event_type, target_id, details) VALUES ('SELF_DESTRUCT_WIPED', 'reaper', ?1)",
                params![format!("Cryptographically wiped {} expired message(s) at {}", wiped_count, now)],
            )?;
        }
        Ok(wiped_count)
    }
}
