"""Authenticated encryption for printer credentials at rest."""
from cryptography.fernet import Fernet, InvalidToken
from . import security_files

PREFIX = "enc:v1:"


def _key(create=False):
    path = security_files.directory() / "printer.key"
    if not path.exists():
        if not create:
            raise RuntimeError("Printer encryption key missing. Restore printer.key; do not generate a replacement.")
        try:
            security_files.create_private(path, Fernet.generate_key())
        except FileExistsError:
            pass
    try:
        return Fernet(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise RuntimeError("Cannot read printer encryption key") from exc


def encrypt(value):
    value = str(value or "")
    if value.startswith(PREFIX):
        raise ValueError("Invalid plaintext printer credential")
    return PREFIX + _key().encrypt(value.encode()).decode()


def decrypt(value):
    if not isinstance(value, str) or not value.startswith(PREFIX):
        raise RuntimeError("Printer credential is not encrypted")
    try:
        return _key().decrypt(value[len(PREFIX):].encode()).decode()
    except (InvalidToken, UnicodeError) as exc:
        raise RuntimeError("Printer credential could not be decrypted; restore the matching key") from exc


def migrate(db):
    """Validate existing ciphertext before writing anything; never overwrite a lost key."""
    db.execute("PRAGMA secure_delete=ON")
    rows = db.execute("SELECT id,code FROM printers").fetchall()
    has_ciphertext = any(isinstance(value, str) and value.startswith(PREFIX) for _, value in rows)
    _key(create=not has_ciphertext)
    for _, value in rows:
        if isinstance(value, str) and value.startswith(PREFIX):
            decrypt(value)
    pending = [(ident, value) for ident, value in rows
               if not isinstance(value, str) or not value.startswith(PREFIX)]
    if pending:
        with db:
            db.executemany("UPDATE printers SET code=? WHERE id=?",
                           [(encrypt(value), ident) for ident, value in pending])
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
