"""补一批"不同工程师署名"的已闭环历史工单（幂等，可重复运行）。

用途：演示时"同类历史回复参考"里全是自己刚填的那几条，看起来像系统没接真实数据。
本脚本往库里插入若干已闭环工单 + reply 等事件，署名用不同的虚构工程师姓名，
让历史参考列表呈现"别人写的方案"，演示效果更真实。

幂等：固定号段 TS-20261118-01xx，重跑会先删除这批（含事件）再插入，不会累积。
closed_at 故意设得比现有演示单晚，保证历史参考按时间倒序时能排在前面被取到。

用法：
    cd backend && ./.venv/Scripts/python.exe -m scripts.seed_demo_history
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlparse

import pymysql

# (号, 专业组, 标题, 回复摘要, 署名工程师, 关单时间)
ROWS: list[tuple[str, str, str, str, str, str]] = [
    (
        "TS-20261118-0101",
        "account",
        "离职员工共享盘权限回收与账号停用",
        "已按离职交接流程停用该员工域账号并回收共享盘读写权限，在 AD 中禁用账号、"
        "把个人目录移交给直属主管，操作截图留痕并邮件通知部门负责人确认。",
        "张伟",
        "2026-11-18 19:28:00",
    ),
    (
        "TS-20261118-0102",
        "account",
        "外包人员离职后系统权限回收",
        "核对 HR 离职名单后停用外包账号，回收 OA 与 ERP 系统权限，"
        "共享盘个人目录打包归档至部门共享区，无数据外泄风险，流程已闭环。",
        "李强",
        "2026-11-18 19:29:00",
    ),
    (
        "TS-20261118-0103",
        "account",
        "岗位调整后的权限变更与授权审批",
        "撤销原部门共享盘权限，按新岗位重新授权 ERP 查询与审批角色，"
        "已通知本人及双方主管确认，变更记录归档到权限台账。",
        "王芳",
        "2026-11-18 19:30:00",
    ),
    (
        "TS-20261118-0104",
        "desk",
        "3 楼打印机卡纸无法打印处理",
        "现场检查发现纸盒传感器卡纸，已清除卡纸并复位传感器，"
        "更换磨损搓纸轮后连续打印 20 页正常，观察一周无复现。",
        "刘洋",
        "2026-11-18 19:31:00",
    ),
    (
        "TS-20261118-0105",
        "desk",
        "笔记本蓝屏死机系统重装",
        "蓝屏为内存条接触不良，重新插拔并清理金手指后压力测试 2 小时无蓝屏，"
        "顺带把显卡驱动更新到稳定版，机器恢复正常。",
        "陈静",
        "2026-11-18 19:32:00",
    ),
    (
        "TS-20261118-0106",
        "desk",
        "共享盘映射丢失无法访问修复",
        "映射丢失因域策略刷新，已重新建立网络映射并勾选登录时重连，"
        "同时指导用户用 UNC 路径直连，访问恢复正常。",
        "赵磊",
        "2026-11-18 19:33:00",
    ),
    (
        "TS-20261118-0107",
        "network",
        "VPN 客户端连接超时排查",
        "超时为客户端旧版本 TLS 协议不兼容，升级到最新版并重置证书后重连成功，"
        "连续测试 30 分钟无掉线。",
        "孙浩",
        "2026-11-18 19:34:00",
    ),
    (
        "TS-20261118-0108",
        "network",
        "无线 WiFi 频繁掉线优化",
        "掉线系办公区 AP 负载过高，已调整信道并开启负载均衡，"
        "更换用户无线网卡驱动后信号稳定，实测一天无掉线。",
        "周敏",
        "2026-11-18 19:35:00",
    ),
    (
        "TS-20261118-0109",
        "network",
        "DNS 解析异常导致上不了网",
        "解析异常因本地 DNS 缓存污染，已清理缓存并改用内网 DNS 服务器，"
        "网页访问恢复正常，已记录处理步骤进知识库。",
        "吴刚",
        "2026-11-18 19:36:00",
    ),
    (
        "TS-20261118-0110",
        "app",
        "ERP 系统单据保存报错处理",
        "保存报错为单据必填字段校验冲突，已清理异常草稿并指导用户按规范填写，"
        "重新提交保存成功，已同步应用组修复校验逻辑。",
        "郑华",
        "2026-11-18 19:37:00",
    ),
    (
        "TS-20261118-0111",
        "app",
        "OA 审批流打不开排查",
        "审批流打不开因浏览器缓存了旧版脚本，清除缓存并换用新版浏览器后流程正常加载，"
        "已提交工单给应用组优化版本兼容。",
        "钱峰",
        "2026-11-18 19:38:00",
    ),
    (
        "TS-20261118-0112",
        "app",
        "邮箱登录不了账号解锁",
        "登录不了因账号被安全策略临时锁定，核实身份后解锁并重置密码，"
        "指导用户更新客户端配置，收发邮件恢复正常。",
        "冯莉",
        "2026-11-18 19:39:00",
    ),
    (
        "TS-20261118-0113",
        "hardware",
        "文件服务器硬盘告警更换",
        "硬盘 SMART 告警，已热备替换故障盘并重建 RAID 阵列，"
        "数据校验无误，业务无中断，旧盘已按流程报废登记。",
        "蒋勇",
        "2026-11-18 19:40:00",
    ),
    (
        "TS-20261118-0114",
        "hardware",
        "机房 UPS 电源告警处理",
        "UPS 电池老化告警，已更换整组电池并做放电测试，"
        "后备时长恢复设计值，机房供电恢复正常。",
        "韩雪",
        "2026-11-18 19:41:00",
    ),
    (
        "TS-20261118-0115",
        "hardware",
        "台式机内存条故障更换",
        "频繁死机确认为内存条故障，已更换同规格内存条并通过 MemTest 测试，"
        "运行稳定，旧件已回收登记。",
        "曹阳",
        "2026-11-18 19:42:00",
    ),
]

GROUP_LABEL = {
    "desk": "桌面终端",
    "network": "网络通信",
    "app": "应用系统",
    "account": "账号权限",
    "hardware": "硬件设备",
}


def db_config() -> dict:
    """从仓库根 .env 读 DATABASE_URL，避免命令行暴露明文密码。"""
    env_path = Path(__file__).resolve().parents[2] / ".env"
    url = None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASE_URL="):
            url = line.split("=", 1)[1].strip().strip('"').strip("'")
            break
    if not url:
        raise SystemExit("未找到 DATABASE_URL")
    parsed = urlparse(url)
    return {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 3306,
        "user": parsed.username or "root",
        "password": unquote(parsed.password or ""),
        "database": parsed.path.lstrip("/"),
        "charset": "utf8mb4",
    }


def main() -> None:
    conn = pymysql.connect(**db_config())
    prefix = "TS-20261118-01"
    try:
        with conn.cursor() as cur:
            # 报单人 id 从库里查（不写死）：历史单轮流归到张敏/李娜/王磊，
            # 这样"我的报修单"里能看到这些闭环单，验收权归属也可追溯。
            cur.execute(
                "SELECT id FROM sys_user WHERE username IN ('reporter','reporter02','reporter03') "
                "ORDER BY id"
            )
            reporter_ids = [row[0] for row in cur.fetchall()]
            if not reporter_ids:
                raise SystemExit("未找到报单人账号，请先执行 03-seed-rbac.sql")

            cur.execute("SELECT id FROM biz_ticket WHERE ticket_no LIKE %s", (prefix + "%",))
            old_ids = [row[0] for row in cur.fetchall()]
            if old_ids:
                placeholders = ",".join(["%s"] * len(old_ids))
                cur.execute(
                    f"DELETE FROM biz_ticket_event WHERE ticket_id IN ({placeholders})",
                    old_ids,
                )
                cur.execute(
                    f"DELETE FROM biz_ticket WHERE id IN ({placeholders})",
                    old_ids,
                )
            for idx, (ticket_no, group, title, reply, engineer, closed_at) in enumerate(ROWS):
                reporter_id = reporter_ids[idx % len(reporter_ids)]
                cur.execute(
                    "INSERT INTO biz_ticket "
                    "(ticket_no,title,description,group_code,status,is_permission,"
                    "assignee_id,reporter_id,closed_at,create_at,update_at,is_deleted) "
                    "VALUES (%s,%s,%s,%s,'closed',0,NULL,%s,%s,%s,%s,0)",
                    (
                        ticket_no,
                        title,
                        f"{title}，请相关工程师协助处理并反馈处理结果。",
                        group,
                        reporter_id,
                        closed_at,
                        closed_at,
                        closed_at,
                    ),
                )
                tid = cur.lastrowid
                # 完整事件流：分派 → 回复 → 报单人验收（confirm），点详情能看到闭环过程
                reporter_name = ("张敏", "李娜", "王磊")[idx % 3]
                for action, operator, summary in [
                    ("adopt", "李晓", f"已分派给 {engineer}（{GROUP_LABEL[group]}）"),
                    ("reply", engineer, reply),
                    ("confirm", reporter_name, f"{reporter_name}确认：问题已解决，工单闭环"),
                ]:
                    cur.execute(
                        "INSERT INTO biz_ticket_event "
                        "(ticket_id,action,operator_id,operator_name,summary,create_at) "
                        "VALUES (%s,%s,NULL,%s,%s,%s)",
                        (tid, action, operator, summary, closed_at),
                    )
        conn.commit()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT group_code,COUNT(*) FROM biz_ticket "
                "WHERE ticket_no LIKE %s AND status='closed' "
                "GROUP BY group_code ORDER BY group_code",
                (prefix + "%",),
            )
            print("已补齐历史单：", dict(cur.fetchall()))
            cur.execute("SELECT COUNT(*) FROM biz_ticket_event WHERE action='reply'")
            print("库内 reply 事件总数：", cur.fetchone()[0])
    finally:
        conn.close()


if __name__ == "__main__":
    main()
