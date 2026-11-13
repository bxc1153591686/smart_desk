"""分派规则基线单测：这是阶段二"三行对照"里的 A 基线，错了整组指标都不可比。"""

from app.services import ticket_rules


def test_desk_group() -> None:
    rec = ticket_rules.recommend("打印机又卡纸了", "3 楼东侧那台")
    assert rec.group_code == "desk"
    assert rec.is_permission is False
    assert rec.force_second_line is False
    assert rec.confidence > 0


def test_network_group() -> None:
    assert ticket_rules.recommend("VPN 连不上", "在家办公，一直掉线").group_code == "network"


def test_app_group() -> None:
    assert ticket_rules.recommend("ERP 报错", "采购单提交后提示接口异常").group_code == "app"


def test_account_group_is_permission() -> None:
    rec = ticket_rules.recommend("申请开通 MES 账号", "新入职，需要产线权限")
    assert rec.group_code == "account"
    assert rec.is_permission is True
    assert rec.force_second_line is True


def test_permission_wins_over_other_groups() -> None:
    # 标题看着像桌面问题，但语义是权限：必须强制二线，不能按 desktop 派给一线
    rec = ticket_rules.recommend("共享盘权限申请", "需要访问财务共享盘，打印机不用管")
    assert rec.is_permission is True
    assert rec.force_second_line is True


def test_no_hit_returns_none() -> None:
    rec = ticket_rules.recommend("上不去", "已处理")
    assert rec.group_code is None
    assert "手工选择" in rec.reason


def test_title_outweighs_description() -> None:
    # 标题命中网络，描述里提到打印机：网络应排在前面
    rec = ticket_rules.recommend("网络断了", "顺便看下打印机")
    assert rec.candidates[0].group_code == "network"


def test_signature_merges_same_source() -> None:
    a = ticket_rules.source_signature("desk", "EAST", "打印机坏了")
    b = ticket_rules.source_signature("desk", "EAST", "3 楼打印机坏了")
    c = ticket_rules.source_signature("desk", "WEST", "打印机坏了")
    assert a == b
    assert a != c
