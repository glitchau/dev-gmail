"""Encryption of secrets stored in the database (Fernet: AES-128-CBC + HMAC-SHA256)."""

from cryptography.fernet import Fernet

from app.config import get_settings


def new_key() -> str:
    return Fernet.generate_key().decode()


def _fernet() -> Fernet:
    return Fernet(get_settings().encryption_key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()
