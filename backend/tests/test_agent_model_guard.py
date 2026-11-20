"""试跑模型名白名单校验回归。

背景：试跑页模型原来是自由文本，填错模型名会导致本次运行直接失败、还要看报错
才知道原因。前端改成下拉后，仍需后端兜底——API 直调可绕过前端塞任意模型名。
这里锁定：显式传入的无效模型立即 400；清单内模型与 .env 默认模型放行（留空
根本不进校验，由 run() 保证，不必在此测）。
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import settings
from app.core.exceptions import BizException, ErrorCode
from app.services.agent_service import AgentService


def _service_with_models(names: list[str]) -> AgentService:
    """造一个只实现了 scalars().all() 的假 db，够 _ensure_model_allowed 用。"""
    db = MagicMock()
    scalar_result = MagicMock()
    scalar_result.all.return_value = names
    db.scalars = AsyncMock(return_value=scalar_result)
    return AgentService(db)


async def test_invalid_model_rejected() -> None:
    svc = _service_with_models(["qwen-plus", "deepseek-chat"])
    with pytest.raises(BizException) as exc:
        await svc._ensure_model_allowed("nonexistent-model-xxx")
    assert exc.value.code == ErrorCode.PARAM_INVALID
    assert "不在可用清单" in exc.value.msg


async def test_model_in_seed_allowed() -> None:
    svc = _service_with_models(["qwen-plus"])
    # 不该抛异常
    await svc._ensure_model_allowed("qwen-plus")


async def test_env_default_model_always_allowed() -> None:
    # 清单没配过时会回退到 .env 默认模型，那个值也必须能通过校验
    svc = _service_with_models([])
    await svc._ensure_model_allowed(settings.llm_model)


async def test_disabled_model_rejected() -> None:
    # 停用/删除的模型不在 scalars 结果里，等于无效
    svc = _service_with_models(["qwen-plus"])
    with pytest.raises(BizException) as exc:
        await svc._ensure_model_allowed("old-disabled-model")
    assert exc.value.code == ErrorCode.PARAM_INVALID
