# NovaMail — Nova Ltd.

Opinionated, workflow-driven, zero-knowledge encrypted email client with a Web Client + Python SQLite Backend and a native Rust Desktop Client.

## 1. Run the Web Client with a Real Permanent SQLite Database
```bash
python3 db/init_db.py
python3 server.py
```
Then open **http://127.0.0.1:8080** in your browser. Every user, account, email, reply, and self-destruct wipe is persisted directly to `db/novamail.db` on disk.

## 2. Run the Native Rust Desktop Client
```bash
cd novamail-desktop
cargo run --release
```
Built with `eframe`/`egui`, `rusqlite` (bundled SQLite), `x25519-dalek`, `chacha20poly1305`, and `zeroize` for zero-bloat native performance across Windows, macOS, Linux, and MintBug OS.
