"""模型服务管理：清单、默认模型、连通性测试。

## 密钥为什么只存环境变量名

库会进备份、进慢查询日志、进任何一次 `.dump`。密钥进库，等于把它复制到了所有
能读备份的地方。所以表里只存 `api_key_env`（变量名），运行时从 settings/env 取；
换机器改 `.env` 即可，不动库、不发版。

## 连通性测试测什么

不是测"端口通不通"，而是**按真实调用路径打一次最小请求**：Ollama 列出模型、
兼容接口发一句话。这样测出来的"可用"才等于"问答能用"。
失败信息只回受控文案（状态码 + 类型），不回响应体——响应体可能带账号信息。

## 默认模型唯一

由 Service 保证（设默认时先把其他置 0，同事务提交）。不建数据库唯一索引，是因为
"唯一"约束的是"仅一行 is_default=1"，MySQL 没有部分索引，用触发器维护不值得。
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.agent_config import AiAgentConfig
from app.models.model_config import AiModelConfig
from app.schemas.agent import ModelIn, ModelOut, ModelTestOut
from app.services import op_log_service

_DEFAULT_BASE = {
    "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "ollama": "http://127.0.0.1:11434",
}


def _key_value(env_name: str | None) -> str:
    """从进程环境或 settings 里取密钥值：两处都查，因为 .env 可能只被 pydantic 读到。"""
    if not env_name:
        return ""
    return str(os.environ.get(env_name) or getattr(settings, env_name.lower(), "") or "")


class ModelService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------ 查询
    async def list_models(
        self, *, keyword: str | None = None, provider: str | None = None
    ) -> list[ModelOut]:
        stmt = select(AiModelConfig).where(AiModelConfig.is_deleted == 0)
        if provider:
            stmt = stmt.where(AiModelConfig.provider == provider)
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(
                AiModelConfig.model_name.like(like) | AiModelConfig.display_name.like(like)
            )
        rows = (
            await self.db.scalars(stmt.order_by(AiModelConfig.is_default.desc(), AiModelConfig.id))
        ).all()
        return [self._to_out(r) for r in rows]

    # ------------------------------------------------------------------ 写入
    async def create(self, data: ModelIn, user: CurrentUser, ip: str | None) -> ModelOut:
        await self._ensure_unique(data.model_name, None)
        row = AiModelConfig(
            provider=data.provider,
            model_name=data.model_name.strip(),
            display_name=data.display_name.strip(),
            base_url=(data.base_url or "").strip() or None,
            api_key_env=(data.api_key_env or "").strip() or None,
            is_default=0,  # 先建再设默认：避免并发下出现两个默认
            enabled=data.enabled,
            extra=data.extra,
            create_at=datetime.now(),
            update_at=datetime.now(),
        )
        self.db.add(row)
        await self.db.flush()
        if data.is_default == 1:
            if data.enabled != 1:
                raise BizException(ErrorCode.PARAM_INVALID, "停用的模型不能设为默认", 400)
            await self._set_default(row)
        await op_log_service.record(
            self.db,
            user,
            module="model",
            action="create",
            target=f"model:{row.id}",
            detail={"model_name": row.model_name, "provider": row.provider},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(row)
        return self._to_out(row)

    async def update(
        self, model_id: int, data: ModelIn, user: CurrentUser, ip: str | None
    ) -> ModelOut:
        row = await self._require(model_id)
        await self._ensure_unique(data.model_name, model_id)
        row.provider = data.provider
        row.model_name = data.model_name.strip()
        row.display_name = data.display_name.strip()
        row.base_url = (data.base_url or "").strip() or None
        row.api_key_env = (data.api_key_env or "").strip() or None
        row.enabled = data.enabled
        row.extra = data.extra
        row.update_at = datetime.now()
        # 与 set_default() 同一条规则：默认模型必须可用，否则问答页拿不到模型
        if row.is_default == 1 and data.enabled != 1:
            raise BizException(ErrorCode.PARAM_INVALID, "请先切换默认模型，再停用当前默认模型", 400)
        if data.is_default == 1 and row.is_default != 1:
            if data.enabled != 1:
                raise BizException(ErrorCode.PARAM_INVALID, "停用的模型不能设为默认", 400)
            await self._set_default(row)
        elif data.is_default == 0:
            row.is_default = 0
        await op_log_service.record(
            self.db,
            user,
            module="model",
            action="update",
            target=f"model:{row.id}",
            detail={"model_name": row.model_name},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(row)
        return self._to_out(row)

    async def delete(self, model_id: int, user: CurrentUser, ip: str | None) -> None:
        row = await self._require(model_id)
        if row.is_default == 1:
            raise BizException(
                ErrorCode.PARAM_INVALID, "默认模型不能删除，请先把其他模型设为默认", 400
            )
        used = (
            await self.db.scalars(
                select(AiAgentConfig.agent_id).where(
                    AiAgentConfig.model == row.model_name, AiAgentConfig.is_deleted == 0
                )
            )
        ).all()
        if used:
            raise BizException(
                ErrorCode.PARAM_INVALID,
                f"该模型正被智能体使用（{', '.join(used)}），请先改绑再删除",
                400,
            )
        row.is_deleted = 1
        row.update_at = datetime.now()
        await op_log_service.record(
            self.db,
            user,
            module="model",
            action="delete",
            target=f"model:{row.id}",
            detail={"model_name": row.model_name},
            ip=ip,
        )
        await self.db.commit()

    async def set_default(self, model_id: int, user: CurrentUser, ip: str | None) -> ModelOut:
        row = await self._require(model_id)
        if row.enabled != 1:
            raise BizException(ErrorCode.PARAM_INVALID, "停用的模型不能设为默认", 400)
        await self._set_default(row)
        await op_log_service.record(
            self.db,
            user,
            module="model",
            action="set-default",
            target=f"model:{row.id}",
            detail={"model_name": row.model_name},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(row)
        return self._to_out(row)

    # ------------------------------------------------------------------ 连通性
    async def test(self, model_id: int) -> ModelTestOut:
        row = await self._require(model_id)
        started = time.perf_counter()
        ok, message = await self._probe(row)
        return ModelTestOut(
            ok=ok,
            provider=row.provider,
            model_name=row.model_name,
            cost_ms=int((time.perf_counter() - started) * 1000),
            message=message,
        )

    async def _probe(self, row: AiModelConfig) -> tuple[bool, str]:
        base = (row.base_url or _DEFAULT_BASE.get(row.provider) or "").rstrip("/")
        if not base:
            return False, "未配置 base_url"
        timeout = httpx.Timeout(20.0, connect=6.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                if row.provider == "ollama":
                    resp = await client.get(f"{base}/api/tags")
                    if resp.status_code != 200:
                        return False, f"Ollama 返回 {resp.status_code}"
                    names = [m.get("name") for m in (resp.json().get("models") or [])]
                    if row.model_name in names:
                        return True, f"服务可用，已加载 {len(names)} 个模型（含 {row.model_name}）"
                    return False, f"服务可用但未找到模型 {row.model_name}，请先 ollama pull"
                key = _key_value(row.api_key_env)
                if not key:
                    return False, f"环境变量 {row.api_key_env or '（未配置）'} 没有值"
                resp = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": row.model_name,
                        "messages": [{"role": "user", "content": "回复 ok"}],
                        "max_tokens": 8,
                    },
                )
                if resp.status_code == 200:
                    return True, "调用成功"
                if resp.status_code in (401, 403):
                    return False, f"鉴权失败（{resp.status_code}），请检查密钥是否属于该服务商"
                if resp.status_code == 404:
                    return False, "模型不存在（404），请核对调用名"
                if resp.status_code == 429:
                    return False, "触发限流（429），服务本身可用"
                return False, f"服务返回 {resp.status_code}"
        except httpx.TimeoutException:
            return False, "连接超时，请检查 base_url 与网络"
        except httpx.HTTPError as exc:
            return False, f"网络错误：{type(exc).__name__}"
        except asyncio.CancelledError:
            raise

    # ------------------------------------------------------------------ 内部
    async def _set_default(self, row: AiModelConfig) -> None:
        others = (
            await self.db.scalars(
                select(AiModelConfig).where(
                    AiModelConfig.id != row.id, AiModelConfig.is_default == 1
                )
            )
        ).all()
        for other in others:
            other.is_default = 0
        row.is_default = 1

    async def _ensure_unique(self, model_name: str, exclude_id: int | None) -> None:
        stmt = select(AiModelConfig.id).where(
            AiModelConfig.model_name == model_name.strip(), AiModelConfig.is_deleted == 0
        )
        if exclude_id is not None:
            stmt = stmt.where(AiModelConfig.id != exclude_id)
        if (await self.db.scalars(stmt)).first() is not None:
            raise BizException(ErrorCode.PARAM_INVALID, f"模型调用名已存在：{model_name}", 400)

    async def _require(self, model_id: int) -> AiModelConfig:
        row = (
            await self.db.scalars(
                select(AiModelConfig).where(
                    AiModelConfig.id == model_id, AiModelConfig.is_deleted == 0
                )
            )
        ).first()
        if row is None:
            raise BizException(ErrorCode.PARAM_INVALID, "模型不存在或已删除", 404)
        return row

    @staticmethod
    def _to_out(r: AiModelConfig) -> ModelOut:
        return ModelOut(
            id=r.id,
            provider=r.provider,
            model_name=r.model_name,
            display_name=r.display_name,
            base_url=r.base_url,
            api_key_env=r.api_key_env,
            api_key_ready=bool(_key_value(r.api_key_env)),
            is_default=r.is_default,
            enabled=r.enabled,
            extra=r.extra,
            create_at=r.create_at,
        )
