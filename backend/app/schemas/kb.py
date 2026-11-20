"""知识库出入参。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class KbDocumentOut(BaseModel):
    id: int
    doc_name: str
    file_type: str
    file_size: int | None = None
    chunk_count: int = 0
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    status: str
    remark: str | None = None
    owner_name: str | None = None
    create_at: datetime


class KbNameCheckItem(BaseModel):
    doc_name: str
    exists: bool
    document_id: int | None = None
    status: str | None = None


class KbChunkOut(BaseModel):
    id: int
    chunk_index: int
    content: str
    page_no: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    token_count: int | None = None


class KbChunksOut(BaseModel):
    document: KbDocumentOut
    chunk_size: int = Field(description="当前生效的分块长度（字符）")
    chunk_overlap: int
    items: list[KbChunkOut]
    total: int
    page: int
    page_size: int


class KbSearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="检索问题")
    top_k: int = Field(default=5, ge=1, le=20, description="返回片段数")
    document_ids: list[int] | None = Field(default=None, description="限定文档范围；空表示全库")
    mode: Literal["vector", "hybrid", "hybrid_rerank"] | None = Field(
        default=None, description="检索方式；不传用配置默认值"
    )
    expand: bool = Field(default=False, description="是否先做同义扩写再检索（多花一次小模型调用）")


class KbSearchHit(BaseModel):
    chunk_id: int
    document_id: int
    doc_name: str
    chunk_index: int
    page_no: int | None = None
    score: float = Field(description="余弦相似度，越大越相近；not 概率")
    content: str
    citation: str = Field(description="引用标识，如「打印机维护手册.pdf 第3页 #12」")
    # 下面四个字段是混合检索的可解释性：为什么这条排在前面，页面上能看出来
    bm25_score: float | None = Field(default=None, description="BM25 关键词分，仅本查询内可比")
    rank_score: float = Field(default=0, description="融合（RRF）或重排分，仅用于排序")
    rerank_score: float | None = Field(default=None, description="重排相关性分")
    matched_by: list[str] = Field(
        default_factory=list, description="命中来源：vector / bm25 / graph"
    )
    graph_score: float | None = Field(default=None, description="图检索得分，仅本路内部可比")
    graph_hops: int | None = Field(default=None, description="图命中跳数：1=实体直连，2=共现扩展")
    graph_via: list[str] = Field(
        default_factory=list, description="图命中的实体路径，解释为什么捞到它"
    )


class RagModuleState(BaseModel):
    """本次检索实际启用的一个 RAG 模块（ModularRAG 策略清单的一行）。"""

    key: str = Field(description="模块标识，如 query_rewrite / vector / graph / rerank")
    name: str = Field(description="模块中文名")
    stage: str = Field(description="检索前 / 检索中 / 检索后 / 进阶")
    enabled: bool = Field(description="本次是否启用")
    detail: str = Field(default="", description="本次实际参数，如模型名、阈值、跳数")


class KbSearchOut(BaseModel):
    query: str
    top_k: int
    mode: str = Field(default="vector", description="本次实际使用的检索方式")
    queries: list[str] = Field(default_factory=list, description="实际参与检索的问句（含改写）")
    hits: list[KbSearchHit] = Field(default_factory=list)
    took_ms: int = 0
    embedding: str = Field(description="本次使用的向量模型，换模型结论不可比")
    rerank: str | None = Field(default=None, description="重排模型；None 表示未重排")
    note: str | None = Field(default=None, description="无结果或降级时的说明，与调用失败区分")
    graph_backend: str = Field(
        default="off", description="图检索后端：neo4j / memory / off（未启用）"
    )
    modules: list[RagModuleState] = Field(
        default_factory=list, description="本次启用的 RAG 模块清单，前端显式展示"
    )


class KbReindexIn(BaseModel):
    chunk_size: int | None = Field(default=None, ge=100, le=2000)
    chunk_overlap: int | None = Field(default=None, ge=0, le=500)


class KbStatsOut(BaseModel):
    documents: int
    ready: int
    failed: int
    chunks: int
    vectors: int
    collection: str
    embedding: str
