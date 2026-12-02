"""匿名身份：一个签名 cookie，没有密码、没有邮箱。

为什么不注册：
    用户就来一次，注册即流失。所以先给一个设备级 uid，「保存」时才把它和行程绑起来。
    跨设备/换浏览器就找不回来——这是可接受的代价，分享链接才是真正持久的东西。

为什么签名而不是直接用随机 uid：
    不签名的话，客户端可以自己改 cookie 冒充别人的 uid，进而读到别人的行程。
    这里用 HMAC-SHA256 把 uid 和签名绑在一起，改一个字节就验不过。

密钥来源：`TRIP_UID_SECRET`。没配置时用进程内随机值（重启后旧 cookie 失效），
只在本地开发可接受；多 worker 部署必须配置，否则各进程签的名字互不认。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from ..config import get_settings
from ..infra.logging import get_logger

logger = get_logger(__name__)

COOKIE_NAME = "trip_uid"
COOKIE_MAX_AGE_S = 180 * 24 * 3600  # 半年

# 进程内兜底密钥：只在没配 TRIP_UID_SECRET 时使用
_fallback_secret: bytes | None = None


def _secret() -> bytes:
    global _fallback_secret
    configured = get_settings().trip_uid_secret.strip()
    if configured:
        return configured.encode("utf-8")
    if _fallback_secret is None:
        _fallback_secret = secrets.token_bytes(32)
        logger.warning(
            "未配置 TRIP_UID_SECRET，使用进程内随机密钥：重启后旧 cookie 会失效（仅适合本地）"
        )
    return _fallback_secret


def new_uid() -> str:
    """32 位十六进制，避免把奇怪字符写进数据库。"""
    return uuid.uuid4().hex


def is_valid_uid(uid: str) -> bool:
    return len(uid) == 32 and all(char in "0123456789abcdef" for char in uid)


def sign(uid: str) -> str:
    """uid.签名，签名是 HMAC-SHA256 的前 32 个十六进制字符。"""
    digest = hmac.new(_secret(), uid.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{uid}.{digest[:32]}"


def verify(value: str) -> str | None:
    """验签通过返回 uid，否则返回 None（不抛异常，调用方当成「没有身份」）。"""
    if not value or "." not in value:
        return None
    uid, _, signature = value.rpartition(".")
    if not is_valid_uid(uid):
        return None
    expected = hmac.new(_secret(), uid.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(signature, expected):
        return None
    return uid
