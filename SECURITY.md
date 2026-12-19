# Farm-it security setup — v0.2.17.1-alpha

This alpha is intended for local, trusted-network operation, not direct internet exposure.

## Before the first restart

Stop Farm-it and back up your data directory, especially farm.db, including any WAL/SHM files if present. Keep this pre-migration backup private: access codes in it may be plaintext. Install updated dependencies:

    python -m pip install -r backend/requirements.txt

Enroll the certificates for existing TLS printers. Review each presented fingerprint and enter YES ALL once for new certificates. Use --individual for one-by-one approval. Changed pins require --replace and individual confirmation (never accept a surprise certificate):

    python scripts/enroll_printer_tls.py --all

For Bambu MQTT (8883) and FTPS (990) this is required. Anycubic MQTT (9883) is also required. For Bambu JPEG cameras, append --camera to enroll port 6000. Confirm each physical printer/IP and compare the displayed SHA-256 fingerprint to a separately trusted fingerprint when available. An initial enrollment without independent fingerprint verification is trust-on-first-use; use a physically controlled LAN. New printers:

    python scripts/enroll_printer_tls.py --ip 192.168.1.100 --adapter bambu_lan
    python scripts/enroll_printer_tls.py --ip 192.168.1.101 --adapter anycubic

Restart after enrollment. If an existing certificate changes, investigate before using --replace. Printers without valid pins cannot connect through those TLS endpoints. Exact pin verification also requires a valid TLS certificate, including validity dates and supported algorithms. No automatic insecure fallback. Bambu RTSPS camera playback is disabled until safe exact TLS pinning is supported by the decoder; P1/A1 JPEG cameras can be enrolled separately.

## Login and LAN

Default: http://127.0.0.1:8080. The first server startup prints a randomly generated admin password **once**. Keep the console/log private. Alternatively set a private FARMIT_ADMIN_PASSWORD of at least 12 characters before startup (never commit it). Default username admin; override using FARMIT_ADMIN_USER. Restart invalidates browser sessions. For password resets, stop Farm-it and remove only auth.json from the security directory; do not delete printer.key. If an environment password is set, changing/removing it takes effect on restart.

To explicitly enable LAN access in the current PowerShell session:

    $env:FARMIT_HOST = "0.0.0.0"
    python backend/run.py

Use http://farmit.local:8080 or the server's LAN IP if mDNS is unavailable. Existing BAMBUFARM_HOST overrides also work when FARMIT_HOST is unset. HTTP Basic credentials and session cookies are exposed to network observers over plain HTTP. Use a trusted isolated LAN with firewall restrictions, or a correctly configured HTTPS reverse proxy, and do not port-forward. There is no per-user role management in this alpha.

## Credential storage

The existing printers.code field is migrated to Fernet authenticated ciphertext automatically at startup. Other records and filament weights are retained. Security state is stored outside the repo and data folder:
- Windows: %USERPROFILE%\.farmit\<installation-id>
- Linux: ~/.farmit/<installation-id>

Override with FARMIT_SECURITY_DIR if needed; use a private path outside the database and project. Back up printer.key separately, securely, along with the migration backup. Without it the encrypted database cannot be restored. Keep certificate pins and auth state private; check Windows ACLs. This is encryption at rest, not protection against malware or a logged-in user who can read both the database and key. SQLite secure deletion and vacuuming do not erase older backups, disk snapshots or all storage remnants.

If you roll back to pre-encryption code, restore the private *pre-migration* database backup along with source rollback. That will discard changes made after that backup; never feed encrypted codes to older builds.

Some native printer protocols (Creality WebSocket/HTTP, Moonraker HTTP, Anycubic discovery/handshake and upload) are plaintext or firmware-specific. They are not secured by MQTT/FTPS certificate pinning. Do not expose printer ports or the Farm-it server publicly.

## Development checks

    python -m pip install -r backend/requirements.txt -r requirements-dev.txt
    python -m pytest -q
    python -m ruff check backend scripts tests

CI tests exercise security logic locally, without connecting to physical printers. Perform supervised hardware verification before using the alpha in production.
