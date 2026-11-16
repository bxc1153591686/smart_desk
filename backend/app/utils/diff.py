"""文本对比工具：给 FAQ 版本对比用，纯函数便于单测。"""

import difflib


def unified_diff_lines(
    base_text: str, target_text: str, *, base_label: str, target_label: str
) -> list[str]:
    """返回 unified diff 行（含 ---/+++/@@ 与 +/- 前缀）。

    lineterm="" 是为了让前端逐行渲染时不会每行多出空行；
    对比粒度是「行」，符合 FAQ 正文按步骤分行书写的实际用法。
    """
    return list(
        difflib.unified_diff(
            base_text.splitlines(),
            target_text.splitlines(),
            fromfile=base_label,
            tofile=target_label,
            lineterm="",
        )
    )
