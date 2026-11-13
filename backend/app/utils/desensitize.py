"""出参脱敏（requirements.md「红线」第 3 条：员工姓名/工号出参必须脱敏）。

边界约定：库里存原值，只在 Service → Schema 转换时脱敏。
反过来做（入库即脱敏）会让"谁提的单"无法回溯，也会让唯一性校验失效。
"""


def mask_name(name: str | None) -> str | None:
    """张三 → 张*；欧阳修文 → 欧**文；单字名 → *。"""
    if not name:
        return name
    if len(name) == 1:
        return "*"
    if len(name) == 2:
        return name[0] + "*"
    return name[0] + "*" * (len(name) - 2) + name[-1]


def mask_employee_no(no: str | None) -> str | None:
    """保留前 2 后 2：10086 → 10*86；长度不足 4 时全部打码。"""
    if not no:
        return no
    if len(no) <= 4:
        return "*" * len(no)
    return f"{no[:2]}{'*' * (len(no) - 4)}{no[-2:]}"


def mask_phone(phone: str | None) -> str | None:
    """13800001234 → 138****1234。阶段一用不到，工单扩展字段会用到，先备好。"""
    if not phone:
        return phone
    if len(phone) < 7:
        return "*" * len(phone)
    return f"{phone[:3]}{'*' * (len(phone) - 7)}{phone[-4:]}"
