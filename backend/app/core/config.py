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
    app_name: str = "智枢 SmartDesk"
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

    # ---- 向量库 / RAG ----
    chroma_persist_dir: str = "../chroma_data"
    chroma_collection: str = "smartdesk_kb"
    # 向量化：默认走 DashScope（在线、1024 维、无需下载模型）；
    # local 需自行安装 sentence-transformers，stub 仅供测试（无网络时跑通链路）
    embedding_provider: Literal["dashscope", "local", "stub"] = "dashscope"
    embedding_model: str = "text-embedding-v4"
    embedding_dim: int = 1024
    embedding_batch_size: int = 10  # DashScope 单请求文本条数上限较保守，取 10 稳妥
    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    # 分块：500/100 的理由见 rag/chunker.py 顶部注释（不是随手取的默认值）
    chunk_size: int = 500
    chunk_overlap: int = 100
    rag_top_k: int = 5
    kb_upload_dir: str = "../storage/kb"
    kb_max_file_mb: int = 20

    # ---- 大模型（问答/评估共用；密钥与 embedding 同一把 DashScope key）----
    # 为什么 temperature 固定 0.2：知识问答要"同题同答"，评估多次跑的命中率才可比；
    # 创造性不是这里的目标，答错一个步骤比答得死板更糟。
    llm_provider: Literal["dashscope", "stub"] = "dashscope"
    llm_model: str = "qwen-plus"
    llm_temperature: float = 0.2
    llm_max_tokens: int = 1024
    llm_timeout: float = 60.0
    # 会话记忆：同一会话内持续记忆（问了就一直记着），直到新建会话；只按长度截断最早的部分。
    # 1.6 万字符 ≈ 30 轮问答，够覆盖演示与真实坐席的一次完整会话；再长就只保留最近的，
    # 把更早的提问折成一句提示（见 app/rag/memory.py）。
    memory_max_chars: int = 16000
    # 0 = 整会话记忆（默认）；>0 时退回"最近 K 轮"，仅用于演示对比或排查上下文过长
    memory_turns: int = 0
    # 资料不足阈值：候选里最高的语义相似度低于该值即判定"资料未覆盖"，直接固定话术、不调模型。
    # 取值依据：S6 实测命中类 Top-1 为 0.64~0.75，资料外问题最高 0.44，取中间 0.52。
    # 注意这是**余弦相似度**口径：换排序方式不换口径，否则历史评估结果不可比。
    rag_min_score: float = 0.52

    # ---- 混合检索（阶段二）----
    # 默认检索方式：vector 纯向量 / hybrid 向量+BM25 / hybrid_rerank 再叠一层重排
    rag_mode: Literal["vector", "hybrid", "hybrid_rerank"] = "hybrid_rerank"
    # 每路召回的候选倍数（相对 top_k）：融合要有"备选池"，池子太小 RRF 等于没做
    rag_candidate_factor: int = 3
    # BM25 索引的内存上限：超过就不建索引、退回纯向量（几百篇文档的规模完全够用）
    bm25_max_chunks: int = 20000
    # 重排：none 只融合 / dashscope 调 gte-rerank-v2（APAC 内网调用 <1s）
    rag_rerank_provider: Literal["none", "dashscope"] = "dashscope"
    rag_rerank_model: str = "gte-rerank-v2"
    rag_rerank_timeout: float = 8.0
    # 查询改写：多轮追问转独立问句（chat）＋ 同义扩写（评估/检索页可选开关）
    rag_rewrite_enabled: bool = True

    # ---- GraphRAG（阶段二：知识图谱双路检索）----
    # 默认开启：图检索作为向量/BM25 之外的第三路进 RRF，答辩可直接演示。
    # 关掉后行为与补齐前完全一致，方便做"开/关图检索"的前后对比。
    rag_graph_enabled: bool = True
    graph_max_entities: int = 1500  # 图谱实体上限，长尾实体没有共现边可走，留着只占内存
    graph_neighbours: int = 8  # 每个查询实体沿共现边扩展的邻居数
    # 图检索在融合里的权重与注入上限：图的名次来自"共现密度"，与语义相似度不是同一量纲，
    # 等权会顶掉向量+关键词都命中的片段（实测会把正确段落挤出 top5、回答退化成"资料未覆盖"）。
    # 0.5 的权重 + 3 条上限：只补位、不改判。
    graph_rrf_weight: float = 0.5
    graph_max_inject: int = 3
    graph_neighbour_chunks: int = 30  # 每个邻居实体最多带出的片段数
    # Neo4j 可选：配了 URI 且装了 neo4j 驱动就走真实图库；否则内存图降级，
    # 降级会在检索 note 里说明，不会假装用着 Neo4j。
    neo4j_uri: str = ""
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""

    # ---- LangSmith（APAC 端点缺一不可）----
    langsmith_tracing: bool = False
    # API 端点：亚太区 key 打到美国端点会 401，SDK 也靠这个值决定往哪发
    langsmith_endpoint: str = "https://apac.api.smith.langchain.com"
    langsmith_api_key: str = ""
    langsmith_project: str = "smartdesk"
    # 控制台地址（与 API 端点不同域：API 是 apac.api.*，控制台是 apac.*）
    langsmith_web_url: str = "https://apac.smith.langchain.com"
    # 组织 id 与项目 id：run 深链是 /o/<org>/projects/p/<project>/r/<run>，
    # 这两段 id 只能从控制台地址栏取，无法由项目名推导
    langsmith_org_id: str = ""
    langsmith_project_id: str = ""
    # 项目页地址整段覆盖（不想配 id 时可以直接粘 URL）；留空则用上面三段拼，
    # 拼不出来就只显示 run id，不生成可能 404 的链接
    langsmith_project_url: str = ""

    # ---- 智能体执行边界（agent_spec A-06）----
    # 连续工具调用上限：到顶自动停，不再问模型"还要不要继续"——模型被追问往往会再编一步
    agent_max_tool_calls: int = 5
    # 单次运行的总超时（秒）：ReAct 循环里每步都有模型调用，没有总闸会拖到前端超时
    agent_timeout: float = 120.0

    # ---- 第三方 API 只读工具（阶段三：出网集成，非自建数据源）----
    # 园区天气：派外勤/上门单前看一眼目的地天气（暴雨、高温影响上门安排）。
    # Open-Meteo 免费、无需 key，默认走它；换成内部气象网关只改 base 即可。
    weather_api_base: str = "https://api.open-meteo.com/v1/forecast"
    # 出网超时给得短：外部服务慢不能拖住分派，超时即按"不可用"降级，不影响推荐结论
    weather_timeout: float = 4.0

    # ---- MCP（阶段二：把 ticket_query / faq_propose 拆成独立工具服务）----
    # inproc 进程内直调 / mcp 走 MCP 协议（不可用时自动降级为 inproc，并在结果里注明）
    agent_tool_transport: Literal["inproc", "mcp"] = "inproc"
    agent_mcp_url: str = "http://127.0.0.1:8765/mcp"
    agent_mcp_port: int = 8765
    # 总开关：MCP 服务本身是否参与（关掉后所有工具与阶段一行为一致）
    agent_mcp_enabled: bool = False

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

    def _resolve(self, raw: str) -> Path:
        """相对路径一律相对仓库根解析：uvicorn 的 cwd 可能是 backend/，靠 cwd 会写错目录。"""
        p = Path(raw)
        return p if p.is_absolute() else (REPO_ROOT / raw).resolve()

    @property
    def chroma_path(self) -> Path:
        return self._resolve(self.chroma_persist_dir)

    @property
    def kb_path(self) -> Path:
        return self._resolve(self.kb_upload_dir)


@lru_cache
def get_settings() -> Settings:
    """单例：避免每次依赖注入都重新解析 .env。"""
    return Settings()


settings = get_settings()


def validate_required_settings(cfg: Settings | None = None) -> list[str]:
    """启动自检：返回缺失的关键配置说明，空列表表示就绪。

    只判断"有没有配"，不连库、不发网络请求——数据库还没起属于另一类故障，
    报错必须能和"配置没填"区分开，否则排障方向会被带偏。
    """
    cfg = cfg or settings
    problems: list[str] = []
    if not cfg.database_url and not cfg.mysql_password:
        problems.append("数据库未配置：请填 DATABASE_URL 或 MYSQL_PASSWORD")
    if cfg.embedding_provider == "dashscope" and not cfg.dashscope_api_key:
        problems.append("EMBEDDING_PROVIDER=dashscope 但未填 DASHSCOPE_API_KEY")
    if cfg.llm_provider == "dashscope" and not cfg.dashscope_api_key:
        problems.append("LLM_PROVIDER=dashscope 但未填 DASHSCOPE_API_KEY")
    if cfg.rag_rerank_provider == "dashscope" and not cfg.dashscope_api_key:
        problems.append("RAG_RERANK_PROVIDER=dashscope 但未填 DASHSCOPE_API_KEY")
    return problems
