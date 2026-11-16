"""文件 → 文本。

为什么按页返回：PDF 的引用要能核对到"第几页"，而 rag_chunk 只能存一个 page_no，
所以 PDF 必须逐页独立分块（跨页块没法标注单一页码）。md/txt 没有页概念，page_no 留空。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from app.core.exceptions import BizException, ErrorCode

SUPPORTED = {".md", ".txt", ".pdf"}


@dataclass(frozen=True, slots=True)
class Page:
    page_no: int | None
    text: str


def _decode(raw: bytes) -> str:
    """先按 UTF-8 解，失败退 GB18030（Windows 上导出的 txt 常是 GBK）。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    # 全试过还不行：带替换符强行解，宁可少量乱码也别整篇拒收
    return raw.decode("utf-8", errors="replace")


def load_bytes(filename: str, raw: bytes) -> list[Page]:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise BizException(
            ErrorCode.KB_UNSUPPORTED_FILE,
            f"暂不支持 {ext or '未知'} 格式，仅支持 md / txt / pdf",
        )
    if not raw:
        raise BizException(ErrorCode.KB_PARSE_FAILED, "文件内容为空")

    if ext in {".md", ".txt"}:
        return [Page(page_no=None, text=_decode(raw))]

    try:
        from pypdf import PdfReader  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover
        raise BizException(ErrorCode.KB_PARSE_FAILED, "未安装 pypdf，无法解析 PDF", 500) from exc
    try:
        reader = PdfReader(io.BytesIO(raw))
        pages: list[Page] = []
        for i, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages.append(Page(page_no=i, text=text))
    except Exception as exc:  # pypdf 抛的异常类型很杂，统一转成业务错误
        raise BizException(
            ErrorCode.KB_PARSE_FAILED, f"PDF 解析失败：{type(exc).__name__}"
        ) from exc
    if not pages:
        # 扫描件常见：有页但没有文本层。必须明说，否则用户以为入库成功了
        raise BizException(ErrorCode.KB_PARSE_FAILED, "PDF 未提取到文本（可能是扫描件，需先 OCR）")
    return pages
