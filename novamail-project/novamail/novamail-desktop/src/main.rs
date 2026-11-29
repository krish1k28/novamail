mod crypto;
mod db;
mod triage;

use crypto::ZeroKnowledgeSession;
use db::{Account, MessageRecord, NovaDb, ThreadSummary};
use eframe::egui;

struct NovaMailApp {
    db: NovaDb,
    _zk: ZeroKnowledgeSession,
    accounts: Vec<Account>,
    selected_account: Option<String>,
    selected_workflow: String,
    threads: Vec<ThreadSummary>,
    selected_thread: Option<String>,
    messages: Vec<MessageRecord>,
    search_query: String,
    status_banner: String,
}

impl NovaMailApp {
    fn new(db_path: &str) -> Self {
        let db = NovaDb::open(db_path).expect("Failed to open novamail.db — run db/init_db.py first");
        let accounts = db.list_accounts().unwrap_or_default();
        let threads = db.list_threads(Some("focus"), None).unwrap_or_default();
        let selected_thread = threads.first().map(|t| t.id.clone());
        let messages = selected_thread
            .as_deref()
            .and_then(|id| db.list_messages(id).ok())
            .unwrap_or_default();

        Self {
            db,
            _zk: ZeroKnowledgeSession::new(),
            accounts,
            selected_account: None,
            selected_workflow: "focus".to_string(),
            threads,
            selected_thread,
            messages,
            search_query: String::new(),
            status_banner: "Zero-Knowledge E2EE Active • SQLite WAL Synced".to_string(),
        }
    }

    fn refresh_threads(&mut self) {
        if let Ok(wiped) = self.db.reap_expired_messages() {
            if wiped > 0 {
                self.status_banner = format!("Self-destruct reaper wiped {} expired message(s)", wiped);
            }
        }
        self.threads = self
            .db
            .list_threads(Some(&self.selected_workflow), self.selected_account.as_deref())
            .unwrap_or_default();
        if let Some(tid) = &self.selected_thread {
            self.messages = self.db.list_messages(tid).unwrap_or_default();
        }
    }
}

impl eframe::App for NovaMailApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        egui::TopBottomPanel::top("top_bar").show(ctx, |ui| {
            ui.horizontal(|ui| {
                ui.heading("NovaMail");
                ui.separator();
                ui.add(egui::TextEdit::singleline(&mut self.search_query).hint_text("Search encrypted mail..."));
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    ui.label(&self.status_banner);
                });
            });
        });

        egui::SidePanel::left("workflow_rail").default_width(220.0).show(ctx, |ui| {
            ui.heading("Accounts");
            if ui.selectable_label(self.selected_account.is_none(), "All Unified Accounts").clicked() {
                self.selected_account = None;
                self.refresh_threads();
            }
            for acc in &self.accounts.clone() {
                let selected = self.selected_account.as_deref() == Some(&acc.id);
                if ui.selectable_label(selected, format!("{} ({})", acc.display_name, acc.provider)).clicked() {
                    self.selected_account = Some(acc.id.clone());
                    self.refresh_threads();
                }
            }

            ui.separator();
            ui.heading("Workflows");
            for (slug, label) in [
                ("focus", "Focus Inbox"),
                ("reply_needed", "Reply Needed"),
                ("waiting_on", "Waiting On"),
                ("feed", "Newsletter Feed"),
                ("paper_trail", "Paper Trail"),
                ("vault", "Encrypted Vault"),
            ] {
                if ui.selectable_label(self.selected_workflow == slug, label).clicked() {
                    self.selected_workflow = slug.to_string();
                    self.refresh_threads();
                }
            }
        });

        egui::SidePanel::left("thread_list").default_width(340.0).show(ctx, |ui| {
            ui.heading("Threads");
            egui::ScrollArea::vertical().show(ui, |ui| {
                for thr in &self.threads.clone() {
                    let is_sel = self.selected_thread.as_deref() == Some(&thr.id);
                    let title = if thr.is_unread {
                        format!("● {}", thr.subject)
                    } else {
                        thr.subject.clone()
                    };
                    if ui.selectable_label(is_sel, title).clicked() {
                        self.selected_thread = Some(thr.id.clone());
                        self.messages = self.db.list_messages(&thr.id).unwrap_or_default();
                    }
                    ui.label(egui::RichText::new(&thr.snippet).small().weak());
                    ui.separator();
                }
            });
        });

        egui::CentralPanel::default().show(ctx, |ui| {
            if let Some(tid) = self.selected_thread.clone() {
                ui.horizontal(|ui| {
                    if ui.button("Move → Reply Needed").clicked() {
                        let _ = self.db.move_thread_workflow(&tid, "reply_needed");
                        self.refresh_threads();
                    }
                    if ui.button("Move → Paper Trail").clicked() {
                        let _ = self.db.move_thread_workflow(&tid, "paper_trail");
                        self.refresh_threads();
                    }
                });
                ui.separator();
                egui::ScrollArea::vertical().show(ui, |ui| {
                    for msg in &self.messages {
                        ui.group(|ui| {
                            ui.horizontal(|ui| {
                                ui.strong(&msg.sender_name);
                                ui.weak(format!("<{}>", msg.sender_email));
                                if msg.is_encrypted {
                                    ui.colored_label(egui::Color32::from_rgb(16, 185, 129), format!("🔒 {}", msg.encryption_algo));
                                }
                                if let Some(ttl) = msg.self_destruct_seconds {
                                    ui.colored_label(egui::Color32::from_rgb(245, 158, 11), format!("⏱ {}s Self-Destruct", ttl));
                                }
                            });
                            ui.add_space(6.0);
                            if msg.is_wiped {
                                ui.colored_label(egui::Color32::RED, "[WIPED — ZERO-KNOWLEDGE SHRED COMPLETE]");
                            } else if let Some(body) = &msg.body_plaintext {
                                ui.label(body);
                            } else {
                                ui.weak("[Encrypted Sealed Payload — Decrypt in Vault]");
                            }
                        });
                        ui.add_space(8.0);
                    }
                });
            } else {
                ui.centered_and_justified(|ui| {
                    ui.label("Select a thread to read");
                });
            }
        });
    }
}

fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions::default();
    eframe::run_native(
        "NovaMail Desktop (Rust)",
        options,
        Box::new(|_cc| Ok(Box::new(NovaMailApp::new("../db/novamail.db")))),
    )
}
