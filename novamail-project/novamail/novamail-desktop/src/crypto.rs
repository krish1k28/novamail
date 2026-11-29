use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use chacha20poly1305::{
    aead::{Aead, KeyInit},
    XChaCha20Poly1305, XNonce,
};
use rand_core::{OsRng, RngCore};
use x25519_dalek::{PublicKey, StaticSecret};
use zeroize::Zeroize;

pub struct ZeroKnowledgeSession {
    secret: StaticSecret,
    pub public_key: PublicKey,
}

impl ZeroKnowledgeSession {
    pub fn new() -> Self {
        let secret = StaticSecret::random_from_rng(OsRng);
        let public_key = PublicKey::from(&secret);
        Self { secret, public_key }
    }

    pub fn encrypt_for(&self, recipient_pub: &PublicKey, plaintext: &str) -> Result<String, String> {
        let shared = self.secret.diffie_hellman(recipient_pub);
        let mut key_bytes = *shared.as_bytes();
        let cipher = XChaCha20Poly1305::new((&key_bytes).into());

        let mut nonce_bytes = [0u8; 24];
        OsRng.fill_bytes(&mut nonce_bytes);
        let nonce = XNonce::from_slice(&nonce_bytes);

        let ciphertext = cipher
            .encrypt(nonce, plaintext.as_bytes())
            .map_err(|e| format!("Encryption failed: {e}"))?;

        key_bytes.zeroize();

        let mut combined = Vec::with_capacity(24 + ciphertext.len());
        combined.extend_from_slice(&nonce_bytes);
        combined.extend_from_slice(&ciphertext);
        Ok(B64.encode(combined))
    }

    pub fn decrypt_from(&self, sender_pub: &PublicKey, b64_payload: &str) -> Result<String, String> {
        let raw = B64
            .decode(b64_payload)
            .map_err(|e| format!("Invalid base64 payload: {e}"))?;
        if raw.len() < 24 {
            return Err("Malformed ciphertext payload".into());
        }
        let (nonce_bytes, ct) = raw.split_at(24);
        let shared = self.secret.diffie_hellman(sender_pub);
        let mut key_bytes = *shared.as_bytes();
        let cipher = XChaCha20Poly1305::new((&key_bytes).into());
        let nonce = XNonce::from_slice(nonce_bytes);

        let plaintext = cipher
            .decrypt(nonce, ct)
            .map_err(|_| "Zero-knowledge decryption failed: key mismatch or tampered data".to_string())?;

        key_bytes.zeroize();
        String::from_utf8(plaintext).map_err(|e| format!("UTF-8 error: {e}"))
    }
}
