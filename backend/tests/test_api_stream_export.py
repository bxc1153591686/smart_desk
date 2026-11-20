"""两个新接口的 API 层测试：SSE 事件序列 + CSV 响应头。

Service 层已有独立测试；这里只钉住传输契约——
SSE 必须"若干 delta 后跟一个 done"，CSV 必须带 BOM 且文件名安全。
用 mock 打掉 DB/模型，测试不依赖外网与演示数据。
"""

import json
from unittest.mock import AsyncMock, patch

from app.api.v1.chat import ask_stream
from app.api.v1.eval import export_csv
from app.schemas.chat import ChatAskIn


async def test_ask_stream_emits_delta_then_done():
    async def fake_ask(data, user, ip, on_delta=None):
        # 模拟 Service 边生成边回调：两个增量后给出完整结果
        if on_delta:
            await on_delta("第一段")
            await on_delta("第二段")
        return {"answer": {"id": 1, "content": "第一段第二段"}, "session": {"id": 9}}

    with (
        patch("app.api.v1.chat.ChatService") as svc_cls,
        patch("app.api.v1.chat.client_ip", return_value=None),
    ):
        svc_cls.return_value.ask = AsyncMock(side_effect=fake_ask)
        resp = await ask_stream(
            db=None, user=None, request=None, data=ChatAskIn(question="测试")
        )
        raw = "".join([chunk async for chunk in resp.body_iterator])

    assert "text/event-stream" in resp.media_type
    events = [
        json.loads(line[5:].strip()) for line in raw.splitlines() if line.startswith("data:")
    ]
    assert [e["type"] for e in events] == ["delta", "delta", "done"]
    assert events[0]["text"] == "第一段"
    assert events[-1]["data"]["answer"]["id"] == 1


async def test_export_csv_response_headers_and_bom():
    with patch("app.api.v1.eval.EvalService") as svc_cls:
        svc_cls.return_value.export_csv = AsyncMock(return_value="\ufeff运行名称,问题\nrun,q\n")
        resp = await export_csv(db=None, _=None, run_name="run 测试/1")

    assert resp.status_code == 200
    assert "text/csv" in resp.media_type
    assert resp.body.startswith(b"\xef\xbb\xbf")  # BOM：Excel 双击不乱码
    # 文件名只留 ASCII：中文/斜杠/空格都被替换，不会破坏 Content-Disposition
    assert "eval-run_1.csv" in resp.headers["content-disposition"]
