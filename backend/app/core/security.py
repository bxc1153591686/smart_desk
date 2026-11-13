"""密码哈希与 JWT 签发/校验。

三个刻意的选择：
1. 直接用 bcrypt，不用 passlib。passlib 已停止维护，且与 bcrypt>=4.1 的
   `__about__` 探测有兼容告警；bcrypt 本身 API 只有两三个函数，包一层就够了。
2. bcrypt 有 72 字节上限（bcrypt 5 起超长直接抛 ValueError，不再静默截断），
   这里提前拦成业务错误码，避免 500。
3. access token 里带权限快照（perms）。这是「角色权限保存后需重新登录生效」的
   实现方式——不改库里的 token 版本号，也不引 Redis，重新登录即拿到新快照。
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import bcrypt
import jwt

from app.core.config import settings
from app.core.exceptions import BizException, ErrorCode

logger = logging.getLogger("smartdesk.security")

# bcrypt 强度：12 轮在本机约 0.25s/次，足够挡住离线爆破又不至于让登录明显变慢
_BCRYPT_ROUNDS = 12
_BCRYPT_MAX_BYTES = 72

TokenType = Literal["access", "refresh"]


def hash_password(plain: str) -> str:
    """明文 → bcrypt 哈希（含盐）。只允许在注册/改密时调用。"""
    raw = plain.encode("utf-8")
    if len(raw) > _BCRYPT_MAX_BYTES:
        raise BizException(ErrorCode.PARAM_INVALID, "密码过长：bcrypt 上限 72 字节")
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """校验密码。哈希损坏时返回 False 而不是抛错——脏数据不该把登录接口打成 500。"""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        logger.warning("密码哈希格式非法，已按校验失败处理")
        return False


def _encode(payload: dict[str, Any]) -> str:
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(
    *, user_id: int, username: str, name: str, role_code: str, perms: list[str]
) -> tuple[str, int]:
    """返回 (token, 有效期秒数)。前端用 expires_in 做「即将过期」提示。"""
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=settings.jwt_access_expire_minutes)
    payload = {
        "sub": str(user_id),  # PyJWT 2.10+ 要求 sub 为字符串
        "typ": "access",
        "username": username,
        # 姓名放 token 里：写事件/审计要留操作人姓名快照，避免每次写操作多查一次用户表
        "name": name,
        "role": role_code,
        "perms": perms,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return _encode(payload), settings.jwt_access_expire_minutes * 60


def create_refresh_token(*, user_id: int) -> str:
    """refresh 只带身份不带权限：换新 access 时从库里重新读角色矩阵。"""
    now = datetime.now(UTC)
    expire = now + timedelta(days=settings.jwt_refresh_expire_days)
    payload = {
        "sub": str(user_id),
        "typ": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return _encode(payload)


def decode_token(token: str, *, expected: TokenType) -> dict[str, Any]:
    """解码并校验类型。401 的两种语义在这里就分好，前端据此决定「跳登录」还是「静默刷新」。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise BizException(ErrorCode.TOKEN_EXPIRED, "登录已过期，请重新登录", 401) from exc
    except jwt.InvalidTokenError as exc:
        raise BizException(ErrorCode.UNAUTHORIZED, "登录凭证无效", 401) from exc

    if payload.get("typ") != expected:
        # 用 refresh 当 access 使（或反过来）必须拒绝，否则 refresh 的长有效期就绕过了 30 分钟限制
        raise BizException(ErrorCode.UNAUTHORIZED, "登录凭证类型不正确", 401)
    return payload
