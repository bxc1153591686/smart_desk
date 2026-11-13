"""脱敏规则单测（红线第 3 条：姓名/工号出参必须脱敏）。"""

from app.utils.desensitize import mask_employee_no, mask_name, mask_phone


def test_mask_name() -> None:
    assert mask_name("张") == "*"
    assert mask_name("赵敏") == "赵*"
    assert mask_name("系统管理员") == "系***员"
    assert mask_name(None) is None


def test_mask_employee_no() -> None:
    assert mask_employee_no("E10046") == "E1**46"
    assert mask_employee_no("1234") == "****"
    assert mask_employee_no(None) is None


def test_mask_phone() -> None:
    assert mask_phone("13800001234") == "138****1234"
    assert mask_phone(None) is None
