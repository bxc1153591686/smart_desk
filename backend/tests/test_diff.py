"""版本对比工具单测（纯函数，不依赖数据库）。"""

from app.utils.diff import unified_diff_lines


def test_diff_marks_changed_lines() -> None:
    base = "映射网络驱动器\n填地址\n登录"
    target = "先 ping 服务器\n映射网络驱动器\n填地址\n登录"
    lines = unified_diff_lines(base, target, base_label="v1", target_label="v2")

    assert lines[0] == "--- v1"
    assert lines[1] == "+++ v2"
    assert any(line.startswith("@@") for line in lines)
    assert any(line.startswith("+") and "先 ping 服务器" in line for line in lines)
    # 未改动的行保持上下文前缀（空格），不能被误判成新增
    assert any(line.startswith(" ") and "填地址" in line for line in lines)


def test_diff_identical_returns_empty() -> None:
    text = "同样的内容\n第二行"
    assert unified_diff_lines(text, text, base_label="v1", target_label="v2") == []


def test_diff_uses_line_granularity_without_trailing_newlines() -> None:
    lines = unified_diff_lines("A", "B", base_label="v1", target_label="v2")
    # lineterm="" 保证每行不带换行符，前端逐行渲染不会出现空行
    assert all("\n" not in line for line in lines)
