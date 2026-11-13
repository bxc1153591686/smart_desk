"""安全基础件单测：不依赖 MySQL，纯函数级验证。

覆盖的是"错了会静默出事"的几处：
- 密码哈希不能回显明文、错密码必须为 False、脏哈希不能抛 500；
- token 类型必须区分（refresh 当 access 用等于绕过 30 分钟过期）；
- 篡改过的签名必须拒绝。
"""

import pytest

from app.core.exceptions import BizException, ErrorCode
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


def test_password_roundtrip() -> None:
    hashed = hash_password("Admin@123")
    assert hashed.startswith("$2b$")
    assert "Admin@123" not in hashed
    assert verify_password("Admin@123", hashed) is True


def test_wrong_password_rejected() -> None:
    hashed = hash_password("Admin@123")
    assert verify_password("admin@123", hashed) is False


def test_broken_hash_returns_false_instead_of_raising() -> None:
    # 历史脏数据（如手工塞进去的明文）不该把登录接口打成 500
    assert verify_password("whatever", "not-a-bcrypt-hash") is False


def test_password_longer_than_bcrypt_limit_rejected() -> None:
    with pytest.raises(BizException) as exc:
        hash_password("x" * 73)
    assert exc.value.code == ErrorCode.PARAM_INVALID


def test_access_token_carries_permission_snapshot() -> None:
    token, expires_in = create_access_token(
        user_id=7,
        username="frontline",
        name="李晓峰",
        role_code="frontline",
        perms=["ticket:view"],
    )
    payload = decode_token(token, expected="access")
    assert payload["sub"] == "7"
    assert payload["role"] == "frontline"
    assert payload["perms"] == ["ticket:view"]
    assert expires_in == 30 * 60


def test_refresh_token_cannot_be_used_as_access() -> None:
    token = create_refresh_token(user_id=1)
    with pytest.raises(BizException) as exc:
        decode_token(token, expected="access")
    assert exc.value.code == ErrorCode.UNAUTHORIZED
    assert exc.value.http_status == 401


def test_tampered_token_rejected() -> None:
    token, _ = create_access_token(
        user_id=1, username="admin", name="系统管理员", role_code="admin", perms=["system:user"]
    )
    tampered = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
    with pytest.raises(BizException) as exc:
        decode_token(tampered, expected="access")
    assert exc.value.code == ErrorCode.UNAUTHORIZED
