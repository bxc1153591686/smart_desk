"""工单分派的规则基线（阶段一）。

为什么先做规则而不是直接上模型：
设计要求「三行对照」——A 基线=关键词规则、B 基线=向量检索、C=混合检索+重排+契约约束。
阶段一先把 A 基线做成可运行、可解释的版本，阶段二接 Agent 后才有对照物；
否则"智能推荐"没有基准，准确率提升多少说不清。

规则只输出"建议"，不写库、不改状态：所有采纳/改派仍要人点击（B2 红线）。
"""

import hashlib
import re
from dataclasses import dataclass, field

# 5 个专业组的关键词表。顺序无关，命中数与位置（标题权重更高）决定得分。
GROUP_KEYWORDS: dict[str, tuple[str, ...]] = {
    "desk": (
        "电脑",
        "笔记本",
        "台式机",
        "打印机",
        "打印",
        "扫描",
        "蓝屏",
        "死机",
        "卡顿",
        "office",
        "word",
        "excel",
        "ppt",
        "outlook",
        "驱动",
        "显示器",
        "键盘",
        "鼠标",
        "共享盘",
        "网盘",
        "输入法",
        "系统重装",
    ),
    "network": (
        "网络",
        "断网",
        "上不了网",
        "网速",
        "掉线",
        "vpn",
        "无线",
        "wifi",
        "专线",
        "带宽",
        "交换机",
        "路由器",
        "ip",
        "dns",
        "视频会议",
        "腾讯会议",
        "延迟",
        "丢包",
    ),
    "app": (
        "erp",
        "mes",
        "oa",
        "sap",
        "crm",
        "邮件",
        "邮箱",
        "系统",
        "报错",
        "闪退",
        "接口",
        "打不开",
        "登录不了",
        "单据",
        "流程",
        "审批流",
        "数据不对",
        "同步",
    ),
    "account": (
        "账号",
        "帐号",
        "密码",
        "权限",
        "开户",
        "授权",
        "停用",
        "启用",
        "解锁",
        "重置",
        "审批权",
        "角色",
        "域账号",
        "ad",
        "离职",
        "入职",
    ),
    "hardware": (
        "服务器",
        "机房",
        "硬盘",
        "内存",
        "cpu",
        "主板",
        "电源",
        "ups",
        "机柜",
        "打印服务器",
        "存储",
        "阵列",
        "风扇",
        "温度",
    ),
}

# 命中这些词即判为权限类（账号/权限），必须转二线、一线不可采纳自动推荐
PERMISSION_KEYWORDS: tuple[str, ...] = (
    "权限",
    "账号",
    "帐号",
    "开户",
    "授权",
    "停用",
    "启用账号",
    "解锁",
    "重置密码",
    "密码重置",
    "审批权",
    "角色",
    "域账号",
    "离职",
    "入职",
)

# 报单阶段的专业组哨兵：报单人只描述问题，专业组未定；一线在分派台点「生成建议」
# 后才选定真实组并落库。它刻意不写进 sys_dict 的 ticket_group 字典——否则会出现在
# 一线的分组下拉里，被当成可派单的组；显示名走 GROUP_LABEL 兜底。
UNASSIGNED = "unassigned"

GROUP_LABEL: dict[str, str] = {
    UNASSIGNED: "待定组",
    "desk": "桌面终端",
    "network": "网络通信",
    "app": "应用系统",
    "account": "账号权限",
    "hardware": "硬件设备",
}

_TITLE_WEIGHT = 3
_DESC_WEIGHT = 1

_PUNCT = re.compile(r"[\s,，。.;；:：!！?？、/\\|()（）\[\]【】\"'“”‘’\-_]+")


@dataclass(slots=True)
class GroupScore:
    group_code: str
    score: int
    hits: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Recommendation:
    group_code: str | None
    confidence: int
    candidates: list[GroupScore]
    is_permission: bool
    force_second_line: bool
    reason: str


def _normalize(text: str | None) -> str:
    return (text or "").lower()


def score_groups(title: str | None, description: str | None) -> list[GroupScore]:
    """按关键词命中算分：标题 3 分/词，描述 1 分/词。

    不用 TF-IDF：阶段一的语料只有几百条演示工单，IDF 权重不稳定；
    词表是人工按 5 个组的职责边界写的，可解释性比"模型觉得"更重要。
    """
    t = _normalize(title)
    d = _normalize(description)
    result: list[GroupScore] = []

    for group, words in GROUP_KEYWORDS.items():
        hits: list[str] = []
        score = 0
        for word in words:
            in_title = word in t
            in_desc = word in d
            if in_title:
                score += _TITLE_WEIGHT
                hits.append(word)
            elif in_desc:
                score += _DESC_WEIGHT
                hits.append(word)
        if score > 0:
            result.append(GroupScore(group_code=group, score=score, hits=hits))

    result.sort(key=lambda item: (-item.score, item.group_code))
    return result


def is_permission_ticket(title: str | None, description: str | None) -> bool:
    text = _normalize(title) + " " + _normalize(description)
    return any(word in text for word in PERMISSION_KEYWORDS)


def resolve_permission(group_code: str | None, title: str | None, description: str | None) -> int:
    """权限类标记的唯一口径：账号权限组一律 1，其余组按标题/描述关键词再判。

    建单、改组、改派三处都走这里。分开写会漂移：建单时选了账号组→置 1，
    之后改派到桌面组却不重算，就会出现"看着是设备故障、实际被当权限类拦"的单。
    """
    if group_code == "account":
        return 1
    return 1 if is_permission_ticket(title, description) else 0


def recommend(title: str | None, description: str | None) -> Recommendation:
    """产出建议分组 + 是否权限类 + 是否强制二线。

    规则命中为空时返回 group_code=None，让前端显示"无匹配，请手工选择"，
    而不是硬塞一个 default 组——错分比"没建议"更难解释。
    """
    candidates = score_groups(title, description)
    permission = is_permission_ticket(title, description)
    top = candidates[0] if candidates else None
    total = sum(c.score for c in candidates) or 1
    confidence = round(top.score / total * 100) if top else 0

    if top is None:
        reason = "关键词未命中任何专业组，建议手工选择分组"
    elif permission and top.group_code != "account":
        reason = (
            f"命中「{top.hits[0]}」等词，倾向 {GROUP_LABEL.get(top.group_code, top.group_code)}；"
            "但含账号/权限语义，强制转二线人工处理"
        )
    else:
        label = GROUP_LABEL.get(top.group_code, top.group_code)
        hits = "、".join(top.hits[:3])
        reason = f"命中 {len(top.hits)} 个关键词（{hits}），倾向 {label}"

    return Recommendation(
        group_code=top.group_code if top else None,
        confidence=confidence,
        candidates=candidates,
        is_permission=permission,
        # 权限类单一律不走一线自动结果；非权限类也允许人工改派
        force_second_line=permission,
        reason=reason,
    )


def source_signature(group_code: str, campus: str | None, title: str | None) -> str:
    """同源归并指纹：组 + 园区 + 标题关键词集合的 hash。

    标题取前 3 个命中的关键词（按词表顺序去重）而不是原文：
    "打印机又坏了" 与 "3 楼打印机坏了" 原文不同，但同源，必须能进同一批。
    """
    words = sorted({w for w in GROUP_KEYWORDS.get(group_code, ()) if w in _normalize(title)})
    basis = "|".join(
        [group_code, campus or "*", ",".join(words) or _PUNCT.sub("", _normalize(title))]
    )
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]
