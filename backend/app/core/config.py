"""应用配置：pydantic-settings 读取仓库根目录 .env，区分 dev / test / prod。

设计说明：
1. .env 位于仓库根（与 backend/ 同级），因此这里用 parents[3] 反查，避免把工作目录
   当成基准——`uv run` 的 cwd 可能是 backend/ 也可能是仓库根，靠相对路径会飘。
2. DATABASE_URL 允许写同步驱动（.env.example 里是 pymysql），运行时统一转成 aiomysql。
   为什么要转：本项目全部 I/O 走 async/await（技术规范），同步驱动会阻塞事件循环。
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 应用 ----
    app_env: Literal["dev", "test", "prod"] = "dev"
    app_name: str = "智服台 SmartDesk"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    api_prefix: str = "/api/v1"
    debug: bool = True
    sql_echo: bool = False  # 需要看全量 SQL 时临时开，别跟 debug 绑死

    # CORS：精确列出前端地址，禁止 ["*"]（生产带凭证时通配符直接失效）
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # ---- MySQL ----
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_db: str = "smartdesk"
    database_url: str = ""

    # ---- JWT（S3 使用，此处先声明避免后续改动扩散）----
    jwt_secret_key: str = "dev-only-change-me"
    jwt_algorithm: str = "HS256"
    jwt_access_expire_minutes: int = 30
    jwt_refresh_expire_days: int = 7

    # ---- LangSmith（阶段三起使用；APAC 端点缺一不可）----
    langsmith_tracing: bool = False
    langsmith_endpoint: str = "https://apac.api.smith.langchain.com"
    langsmith_api_key: str = ""
    langsmith_project: str = "smartdesk"

    @property
    def async_database_url(self) -> str:
        """同步驱动写法 → 异步驱动写法，避免 .env 两套 URL。"""
        if self.database_url:
            return self.database_url.replace("+pymysql", "+aiomysql").replace(
                "+mysqlconnector", "+aiomysql"
            )
        return (
            f"mysql+aiomysql://{self.mysql_user}:{self.mysql_password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_db}?charset=utf8mb4"
        )


@lru_cache
def get_settings() -> Settings:
    """单例：避免每次依赖注入都重新解析 .env。"""
    return Settings()


settings = get_settings()
