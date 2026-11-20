"""会话记忆窗口的回归：整会话记忆 + 长度兜底。

钉住三件事：
1. 同一会话里问过的都要带着（不是"最近 K 轮"）；
2. 超预算时只丢最早的，且被丢掉的提问要能被上层折成一句提示；
3. 最近一条无论多长都留着——它是本轮问题赖以成立的直接上文。
"""

from types import SimpleNamespace

from app.rag import memory


def _m(role: str, content: str) -> SimpleNamespace:
    return SimpleNamespace(role=role, content=content)


def _session(turns: int, *, pad: int = 10) -> list[SimpleNamespace]:
    """构造 turns 轮问答：用户问题带序号，方便断言顺序。"""
    rows = []
    for i in range(1, turns + 1):
        rows.append(_m("user", f"问题{i}" + "？" + "补充" * pad))
        rows.append(_m("assistant", f"回答{i}" + "。步骤" * pad))
    return rows


def test_whole_session_is_kept_without_budget_pressure():
    rows = _session(12)
    kept, dropped = memory.build(rows, max_chars=100000)
    assert len(kept) == 24
    assert dropped == []
    # 正序：第一条是问题1，最后一条是回答12
    assert kept[0]["content"].startswith("问题1")
    assert kept[-1]["content"].startswith("回答12")


def test_budget_drops_oldest_and_reports_dropped_questions():
    rows = _session(10)
    kept, dropped = memory.build(rows, max_chars=200)
    assert kept, "预算再紧也要留下最近一轮"
    assert dropped, "被截掉的最早提问要能报出来，供上层折成提示"
    assert dropped[0].startswith("问题1")
    # 保留的是"更近"的那几轮：最后一条一定是回答10
    assert kept[-1]["content"].startswith("回答10")
    # 被留下的提问序号都比被丢掉的更靠后
    first_kept_question = next(m["content"] for m in kept if m["role"] == "user")
    assert int(first_kept_question[2]) > int(dropped[-1][2])


def test_newest_message_survives_even_if_longer_than_budget():
    rows = [_m("user", "短问题"), _m("assistant", "长回答" * 500)]
    kept, dropped = memory.build(rows, max_chars=50)
    assert [m["role"] for m in kept] == ["assistant"]
    assert dropped == ["短问题"]


def test_system_rows_and_blank_content_are_ignored():
    rows = [
        _m("system", "本会话此前还讨论过：账号数量"),
        _m("user", "公司内网连不上怎么办"),
        _m("assistant", "   "),
        _m("assistant", "先区分 VPN 没连上还是访问不了内网"),
    ]
    kept, _ = memory.build(rows, max_chars=1000)
    assert [m["role"] for m in kept] == ["user", "assistant"]


def test_max_turns_falls_back_to_recent_turns_for_demo_compare():
    rows = _session(10)
    kept, dropped = memory.build(rows, max_chars=100000, max_turns=2)
    assert len(kept) == 4  # 2 轮 = 4 条
    assert kept[0]["content"].startswith("问题9")
    assert len(dropped) == 8
