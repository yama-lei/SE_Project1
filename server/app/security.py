from __future__ import annotations

import hashlib
import os
import secrets

_ITERATIONS = 210_000


def hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    """返回 (password_hash_hex, salt_hex)。"""
    salt = os.urandom(16) if salt_hex is None else bytes.fromhex(salt_hex)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return digest.hex(), salt.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    """校验密码。失败时不透露是用户名还是密码错（REQ-030）。"""
    calc, _ = hash_password(password, salt_hex)
    return secrets.compare_digest(calc, hash_hex)


def new_token() -> str:
    """生成登录 token。"""
    return secrets.token_urlsafe(32)
