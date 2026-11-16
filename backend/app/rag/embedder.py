"""向量化：文本 → 向量。

三个提供方，用 EMBEDDING_PROVIDER 切换：

| provider | 说明 | 适用 |
| --- | --- | --- |
| dashscope | 阿里云 text-embedding-v4，1024 维，走 /embeddings | 默认；零下载、中文效果好 |
| local | sentence-transformers（需自行 `uv add sentence-transformers`） | 完全离线/内网环境 |
| stub | 字符 n-gram 哈希向量，无网络、确定性 | 只给自动化测试用，**禁止用于演示与评估** |

为什么默认不是本地模型：本地跑 bge 需要 torch（约 2.5GB）+ HuggingFace 下载，而
课程演示机在受限网络下装不全；DashScope 已配好密钥、单次调用 <1s。评估结论里必须
写明实际使用的 embedding 模型与维度——换模型等于换向量空间，历史 collection 必须重建。

stub 的存在理由：`pytest` 要在无网络、无密钥的机器上跑通"分块→入库→检索→删除同步"
整条链路。它按字符二元组哈希到 1024 维，语义能力为零，所以另加一道闸：只有
APP_ENV=test 时才允许实例化。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Protocol

import httpx

from app.core.config import settings
from app.core.exceptions import BizException, ErrorCode

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str
    dim: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class DashScopeEmbedder:
    """DashScope 兼容模式 /embeddings。

    注意 dim：text-embedding-v4 支持 1024/768/... 多档，必须与 collection 维度一致，
    中途改维度会导致已有向量不可用——所以把 dim 写进 collection 的 metadata 做校验依据。
    """

    name = "dashscope"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        dim: int,
        batch_size: int,
        timeout: float = 30.0,
    ) -> None:
        if not api_key:
            raise BizException(
                ErrorCode.KB_EMBEDDING_FAILED,
                "未配置 DASHSCOPE_API_KEY，无法向量化（可改用 EMBEDDING_PROVIDER=local）",
                500,
            )
        self._key = api_key
        self._url = base_url.rstrip("/") + "/embeddings"
        self._model = model
        self._batch = max(1, batch_size)
        self._timeout = timeout
        self.name = f"dashscope:{model}"
        self.dim = dim

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for start in range(0, len(texts), self._batch):
                batch = texts[start : start + self._batch]
                payload = {
                    "model": self._model,
                    "input": batch,
                    "dimensions": self.dim,
                    "encoding_format": "float",
                }
                try:
                    resp = await client.post(
                        self._url,
                        headers={"Authorization": f"Bearer {self._key}"},
                        json=payload,
                    )
                except httpx.HTTPError as exc:
                    raise BizException(
                        ErrorCode.KB_EMBEDDING_FAILED, f"向量化请求失败：{exc}", 502
                    ) from exc
                if resp.status_code != 200:
                    # 不把原始响应整段抛给前端（可能含账号信息），只留前半段 + 状态码
                    raise BizException(
                        ErrorCode.KB_EMBEDDING_FAILED,
                        f"向量化服务返回 {resp.status_code}：{resp.text[:200]}",
                        502,
                    )
                data = resp.json().get("data") or []
                if len(data) != len(batch):
                    raise BizException(
                        ErrorCode.KB_EMBEDDING_FAILED,
                        f"向量化返回条数不符：期望 {len(batch)}，实得 {len(data)}",
                        502,
                    )
                # 不假设返回顺序：按 index 归位（兼容模式文档说有序，但没必要赌）
                ordered = sorted(data, key=lambda item: item.get("index", 0))
                vectors.extend([list(map(float, item["embedding"])) for item in ordered])
        return vectors


class LocalEmbedder:
    """sentence-transformers 本地模型。懒加载：不装依赖时不影响其他 provider 启动。"""

    name = "local"

    def __init__(self, model: str, dim: int | None = None) -> None:
        try:
            from sentence_transformers import SentenceTransformer  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover - 取决于环境
            raise BizException(
                ErrorCode.KB_EMBEDDING_FAILED,
                "未安装 sentence-transformers，无法使用 local embedding",
                500,
            ) from exc
        self._model = SentenceTransformer(model)
        self.name = f"local:{model}"
        self.dim = dim or int(self._model.get_sentence_embedding_dimension())

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        # 模型推理是 CPU/GPU 阻塞调用，丢线程池，别卡事件循环
        arr = await asyncio.to_thread(
            self._model.encode, texts, normalize_embeddings=True, batch_size=16
        )
        return [list(map(float, row)) for row in arr]


class StubEmbedder:
    """确定性哈希向量，仅用于自动化测试。"""

    name = "stub"

    def __init__(self, dim: int = 1024) -> None:
        if settings.app_env != "test":
            raise BizException(
                ErrorCode.KB_EMBEDDING_FAILED,
                "stub embedding 只允许在 APP_ENV=test 下使用",
                500,
            )
        self.dim = dim

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            for i in range(len(text) - 1):
                gram = text[i : i + 2]
                h = int.from_bytes(hashlib.md5(gram.encode()).digest()[:4], "big")
                vec[h % self.dim] += 1.0
            norm = sum(v * v for v in vec) ** 0.5 or 1.0
            out.append([v / norm for v in vec])
        return out


_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    """单例：模型/HTTP 客户端构造有成本，别每个请求重建。"""
    global _embedder  # noqa: PLW0603 - 进程级单例，与 get_settings 同思路
    if _embedder is not None:
        return _embedder
    provider = settings.embedding_provider
    if provider == "dashscope":
        _embedder = DashScopeEmbedder(
            api_key=settings.dashscope_api_key,
            base_url=settings.dashscope_base_url,
            model=settings.embedding_model,
            dim=settings.embedding_dim,
            batch_size=settings.embedding_batch_size,
        )
    elif provider == "local":
        _embedder = LocalEmbedder(settings.embedding_model, settings.embedding_dim or None)
    else:
        _embedder = StubEmbedder(settings.embedding_dim)
    logger.info("embedding provider=%s dim=%s", _embedder.name, _embedder.dim)
    return _embedder


def reset_embedder() -> None:
    """测试用：切换 provider 后强制重建。"""
    global _embedder  # noqa: PLW0603
    _embedder = None
