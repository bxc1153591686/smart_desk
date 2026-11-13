"""模型服务配置（ai_model_config）：三家服务商的模型清单与默认模型。

为什么不把密钥写在这张表：密钥进库就等于进了备份和日志，内网也不该这么干。
这里只存 api_key_env（环境变量名），运行时从 .env 取；换机器只改 .env 不改库。
"""

from sqlalchemy import JSON, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class AiModelConfig(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "ai_model_config"

    provider: Mapped[str] = mapped_column(
        String(20), index=True, comment="ollama / dashscope / deepseek"
    )
    model_name: Mapped[str] = mapped_column(
        String(64), comment="调用名，如 qwen2.5:7b-instruct-q4_K_M"
    )
    display_name: Mapped[str] = mapped_column(String(64), comment="选择器展示名")
    base_url: Mapped[str | None] = mapped_column(String(200), comment="本地 Ollama 或 API 地址")
    api_key_env: Mapped[str | None] = mapped_column(
        String(64), comment="密钥所在环境变量名，如 DASHSCOPE_API_KEY（不存密钥本体）"
    )
    is_default: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 默认模型（全局唯一，由 Service 保证）",
    )
    enabled: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1", comment="1 启用"
    )
    extra: Mapped[dict | None] = mapped_column(
        JSON, comment="可选参数：上下文长度、是否支持工具调用、显存占用标注"
    )
