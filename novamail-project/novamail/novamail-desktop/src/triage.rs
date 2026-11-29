/// Opinionated inbox triage & noise reduction classifier.
pub fn classify_noise_and_workflow(sender_email: &str, subject: &str) -> (&'static str, f64) {
    let lower_sender = sender_email.to_lowercase();
    let lower_subj = subject.to_lowercase();

    if lower_subj.contains("burn after read") || lower_subj.contains("zero-knowledge") {
        return ("vault", 0.02);
    }
    if lower_sender.contains("noreply") || lower_subj.contains("receipt") || lower_subj.contains("invoice") {
        return ("paper_trail", 0.90);
    }
    if lower_sender.contains("substack") || lower_sender.contains("weekly") || lower_subj.contains("digest") {
        return ("feed", 0.85);
    }
    if lower_subj.contains("review") || lower_subj.contains("sign-off") || lower_subj.contains("?") {
        return ("reply_needed", 0.10);
    }
    ("focus", 0.15)
}
