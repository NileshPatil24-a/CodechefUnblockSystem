from functools import lru_cache
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken

from app.config import BASE_DIR


KEY_FILE = BASE_DIR / ".secret.key"


@lru_cache
def _get_fernet() -> Fernet:
    if KEY_FILE.exists():
        key = KEY_FILE.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        KEY_FILE.write_bytes(key)
    return Fernet(key)


def encrypt_secret(plain_text: str) -> str:
    """Encrypt a sensitive credential before storing in the database."""
    if not plain_text:
        return ""
    return _get_fernet().encrypt(plain_text.encode("utf-8")).decode("utf-8")


def decrypt_secret(cipher_text: str) -> str:
    """Decrypt a stored credential when needed by browser automation."""
    if not cipher_text:
        return ""
    try:
        return _get_fernet().decrypt(cipher_text.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""
