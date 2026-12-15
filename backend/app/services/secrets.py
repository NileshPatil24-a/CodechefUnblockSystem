import os
from functools import lru_cache
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken

from app.config import BASE_DIR


def _key_file() -> Path:
    data_dir = os.getenv("APP_DATA_DIR", "").strip()
    base = Path(data_dir) if data_dir else BASE_DIR
    base.mkdir(parents=True, exist_ok=True)
    return base / ".secret.key"


@lru_cache
def _get_fernet() -> Fernet:
    key_file = _key_file()
    if key_file.exists():
        key = key_file.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        key_file.write_bytes(key)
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
