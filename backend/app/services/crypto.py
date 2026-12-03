from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


def _fernet() -> Fernet:
    key = get_settings().session_encryption_key
    if not key:
        raise RuntimeError('SESSION_ENCRYPTION_KEY is not set (python -m app.cli gen-key)')
    return Fernet(key.encode())


def encrypt(plain: str) -> bytes:
    return _fernet().encrypt(plain.encode())


def decrypt(token: bytes) -> str:
    try:
        return _fernet().decrypt(bytes(token)).decode()
    except InvalidToken as e:  # wrong key
        raise RuntimeError('cannot decrypt MTProto session: SESSION_ENCRYPTION_KEY changed?') from e
