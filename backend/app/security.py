"""口令哈希、会话令牌与邀请码：只用标准库，不引入认证依赖。

口令用 PBKDF2-HMAC-SHA256 加盐慢哈希，存储串自带迭代次数，以后调参不会让旧口令失效。
邀请码按 spec 决策 11 固定 6 位数字， uniqueness 由 ``learners.invite_code`` 约束把关。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

_PBKDF2_ITERATIONS = 120_000
_SALT_BYTES = 16
_ALGORITHM = "pbkdf2_sha256"


def hash_password(password: str) -> str:
    """生成可存库的口令摘要：算法$迭代次数$盐$摘要。"""
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"{_ALGORITHM}${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """校验口令；存储串损坏或算法不认识时一律判失败，不把异常漏给端点。"""
    try:
        algorithm, iterations_text, salt_hex, digest_hex = stored.split("$")
        if algorithm != _ALGORITHM:
            return False
        iterations = int(iterations_text)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual.hex(), digest_hex)


def new_session_token() -> str:
    """会话令牌：URL 安全的高熵随机串，Cookie 与数据库里存的都是它。"""
    return secrets.token_urlsafe(32)


def new_invite_code() -> str:
    """6 位邀请码，含前导零；碰撞由调用方在数据库唯一约束下重试。"""
    return f"{secrets.randbelow(1_000_000):06d}"
