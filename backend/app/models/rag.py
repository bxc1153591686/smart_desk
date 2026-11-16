"""知识库文档与分块（rag_document / rag_chunk）。

分工：MySQL 存"文本 + 位置 + 元信息"，Chroma 只存向量。为什么不全放 Chroma：
向量库不适合做分页、统计、软删除与事务；而 MySQL 里没有向量索引也搜不了——
两边各存一份，MySQL 是事实源，Chroma 是索引，删除文档必须两边同步（rag_spec 要求）。

chunk_index 与 document_id 联合唯一：重新分块时按 (document_id, chunk_index) upsert，
避免同一位置出现两条片段导致检索结果重复。
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class RagDocument(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "rag_document"

    doc_name: Mapped[str] = mapped_column(String(200), index=True, comment="文档名")
    file_type: Mapped[str] = mapped_column(String(20), comment="md / txt / pdf / docx")
    file_path: Mapped[str | None] = mapped_column(String(300), comment="落盘相对路径")
    file_size: Mapped[int | None] = mapped_column(BigInteger, comment="字节数")
    chunk_count: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="分块数，删除时核对用"
    )
    # 记录入库时实际用的分块参数：R-04 要做「分块长度/重叠」对比，事后必须能说清
    # 每篇文档是按什么参数切的，否则改了默认值就再也复现不出当时的片段
    chunk_size: Mapped[int | None] = mapped_column(SmallInteger, comment="入库时块长（字符）")
    chunk_overlap: Mapped[int | None] = mapped_column(SmallInteger, comment="入库时重叠（字符）")
    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        server_default="pending",
        index=True,
        comment="pending 待处理 / ready 已入库 / failed 失败",
    )
    owner_id: Mapped[int | None] = mapped_column(BigInteger, comment="上传人")
    remark: Mapped[str | None] = mapped_column(String(300), comment="版本/适用范围说明")


class RagChunk(Base, PkMixin):
    __tablename__ = "rag_chunk"

    # 不单独建索引：uq_chunk_doc_index 的唯一索引以 document_id 为前缀，按文档查片段能命中
    document_id: Mapped[int] = mapped_column(BigInteger, comment="文档 id")
    chunk_index: Mapped[int] = mapped_column(SmallInteger, comment="块序号，从 0 开始")
    content: Mapped[str] = mapped_column(Text, comment="块文本")
    page_no: Mapped[int | None] = mapped_column(SmallInteger, comment="PDF 页码，1 起；md/txt 为空")
    char_start: Mapped[int | None] = mapped_column(comment="原文起始字符偏移")
    char_end: Mapped[int | None] = mapped_column(comment="原文结束字符偏移")
    token_count: Mapped[int | None] = mapped_column(SmallInteger, comment="估算 token 数")
    vector_id: Mapped[str | None] = mapped_column(
        String(64), comment="Chroma 中的向量 id，删除时按此精确删除"
    )
    create_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="创建时间"
    )

    __table_args__ = (UniqueConstraint("document_id", "chunk_index", name="uq_chunk_doc_index"),)
