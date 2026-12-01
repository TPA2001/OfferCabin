"""授权码加密存储

使用 Fernet 对称加密，密钥由应用 SECRET_KEY 派生。
授权码是邮箱的敏感凭据，绝不以明文落库。
"""
import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

logger = logging.getLogger(__name__)


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plain: str) -> str:
    """加密授权码（返回可直接落库的字符串）"""
    if not plain:
        raise ValueError("授权码不能为空")
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    """解密授权码；SECRET_KEY 轮换导致解密失败时返回空串（引导用户重新绑定）"""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError) as e:
        logger.warning("授权码解密失败（可能 SECRET_KEY 已轮换）: %s", e)
        return ""


def mask_account(email: str) -> str:
    """邮箱脱敏展示：ab1234567@qq.com → ab****7@qq.com"""
    try:
        local, domain = email.split("@", 1)
    except ValueError:
        return email
    if len(local) <= 2:
        masked = local[0] + "****"
    else:
        masked = local[0] + "****" + local[-1]
    return f"{masked}@{domain}"
