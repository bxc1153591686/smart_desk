"""补充 FAQ 候选复核页的演示数据（幂等，可重复运行）。

背景：候选复核页默认筛选「待复核(pending)」，角标也取 pending 总数。
历史数据里 pending 已被清空（全是 approved/rejected），演示时点进去是空列表、
角标为 0，无法现场演示「复核生效 → 生成版本 → 版本对比」与「驳回」。

本脚本走真实 REST API 起草候选（而非裸写库），因此起草审计日志、
来源溯源都是真的；保持 pending 状态不动，留给演示现场人工复核。

红线合规：起草用一线账号 frontline（李晓峰，有 faq:propose 无 faq:confirm），
复核留给管理员，保证「起草人 ≠ 复核人」。

幂等：按标题精确匹配现有候选（任意状态），已存在则跳过，重复运行不重复塞。

用法：
    cd backend && ./.venv/Scripts/python.exe -m scripts.seed_faq_candidates_demo
    # 服务需先启动（start.cmd）
"""

from __future__ import annotations

import os

import httpx

BASE_URL = os.getenv("SMARTDESK_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
API_PREFIX = "/api/v1"
ADMIN_USER = "admin"                 # 读列表查重需要 faq:confirm 权限
ADMIN_PASSWORD = os.getenv("SMARTDESK_ADMIN_PASSWORD", "Admin@123")
PROPOSER_USER = "frontline"          # 李晓峰：有起草权、无复核权
PROPOSER_PASSWORD = os.getenv("SMARTDESK_FRONTLINE_PASSWORD", "Smart@123")

# 演示候选。前三条内容规范，适合现场演示「复核生效」；
# 最后一条刻意写得口语、无依据，适合演示「驳回」并填驳回原因。
DEMO_CANDIDATES: list[dict] = [
    {
        "title": "Excel 打开共享表格提示“文件已被锁定”无法编辑",
        "content": (
            "【现象】多人同时打开部门共享盘上的 Excel 台账，提示“文件已被用户 XXX 锁定，"
            "是否以只读方式打开”，无法保存编辑。\n"
            "【排查】检查该文件的 ~$ 临时锁文件是否残留；确认是否有人异常退出或网络中断"
            "导致锁未释放。\n"
            "【处理】确认无人在编辑后，删除同目录下的 ~$ 开头的隐藏锁文件；"
            "若仍提示，请对应同事关闭 Excel 后重新打开。\n"
            "【验证】重新打开文件可正常编辑并保存，多名同事交叉确认不再弹出锁定提示。"
        ),
        "source_event_ids": [],
    },
    {
        "title": "会议室投影仪 HDMI 接入无画面，切换输入源无效",
        "content": (
            "【现象】会议室投影仪接笔记本 HDMI 后显示无信号，遥控器切换输入源到 HDMI 仍无画面。\n"
            "【排查】确认笔记本已开启外接显示（Win+P 选择“复制/扩展”）；换一根 HDMI 线、"
            "换一个接口交叉测试；确认投影仪信号源菜单选的是对应接口。\n"
            "【处理】多为线缆接触不良或分辨率不兼容：更换合格 HDMI 线，"
            "或将笔记本输出分辨率降至 1920x1080@60Hz 后重接。\n"
            "【验证】投影画面正常显示，画面稳定无闪烁，会议结束后可正常切回待机。"
        ),
        "source_event_ids": [],
    },
    {
        "title": "企业微信电脑端收不到消息，手机端推送正常",
        "content": (
            "【现象】企业微信电脑端长时间不收到新消息，需手动切到前台才刷新；手机端推送正常。\n"
            "【排查】确认电脑端为最新版本；检查是否开启了“免打扰/消息聚合”设置；查看系统代理或公司网关是否限制了长连接。\n"
            "【处理】退出电脑端重新登录，关闭消息免打扰；如使用代理，在企业微信网络设置中确认代理配置正确后重启客户端。\n"
            "【验证】让同事发送测试消息，电脑端可在数秒内实时收到并弹出提醒，无需手动刷新。"
        ),
        "source_event_ids": [],
    },
    {
        "title": "门禁卡偶尔刷不开（这条内容不合格，用于演示驳回）",
        "content": (
            "这个就是偶尔会这样，多刷几次或者等一会儿就好了，具体原因不太清楚，"
            "反正是门禁系统的问题，重新发卡也没用，大家多试几次吧。"
        ),
        "source_event_ids": [],
    },
]


def login(client: httpx.Client, username: str, password: str) -> None:
    resp = client.post("/auth/login", json={"username": username, "password": password})
    resp.raise_for_status()
    token = resp.json()["data"]["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})


def main() -> None:
    base = BASE_URL + API_PREFIX
    # 两个客户端：reader 用管理员读列表查重（需 faq:confirm），writer 用一线起草
    with httpx.Client(base_url=base, timeout=20) as reader, httpx.Client(
        base_url=base, timeout=20
    ) as writer:
        login(reader, ADMIN_USER, ADMIN_PASSWORD)
        login(writer, PROPOSER_USER, PROPOSER_PASSWORD)

        # 现有候选标题（全状态）：按标题精确查重，保证幂等
        existing: set[str] = set()
        page = 1
        while True:
            res = reader.get(
                "/faq/candidates", params={"page": page, "page_size": 100}
            ).json()["data"]
            existing.update(it["title"] for it in res["items"])
            if page * res["page_size"] >= res["total"]:
                break
            page += 1

        created = skipped = 0
        for item in DEMO_CANDIDATES:
            if item["title"] in existing:
                print(f"[跳过] {item['title']}（候选已存在）")
                skipped += 1
                continue
            resp = writer.post("/faq/candidates", json=item)
            if resp.status_code == 200:
                created += 1
                print(f"[新增待复核] {item['title']}")
            else:
                print(f"[失败] {item['title']} → {resp.status_code} {resp.text[:200]}")

        # 核对最终结果
        res = reader.get(
            "/faq/candidates", params={"page": 1, "page_size": 1, "status": "pending"}
        ).json()["data"]
        print(f"\n完成：新增 {created}，跳过 {skipped}；当前待复核候选共 {res['total']} 条")
        print("（幂等：再次运行应显示新增 0、跳过 4）")
        print("演示提示：用 admin 登录 → FAQ → 候选复核，前三条可复核生效，最后一条演示驳回。")


if __name__ == "__main__":
    main()
