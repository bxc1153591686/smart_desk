---
description: 同任务复跑校验——读当日日志最后一条任务，按其验收口径重跑并输出通过/未通过清单
---

# /harness-verify — 同任务复跑校验

## 触发口径（02 方案组件五：反馈循环）
1. 读取 `.codebuddy/memory/YYYY-MM-DD.md`（当天日期）中**最后一条**任务记录，提取其「验收口径」。
2. 按该口径原样重跑，不做范围扩张、不顺手改代码。
3. 输出「通过 / 未通过」清单：每条给出验收项、实际结果、证据（命令输出或文件位置）。
4. 未通过项：先写/更新对应 `.codebuddy/skills/*/SKILL.md`，再复跑一次；同一问题第二次出现必须升级为技能或 `CODEBUDDY.md` 硬规则，不允许口头提醒。
5. 结果追加到当日日志（append-only，不覆写历史条目）。

## 固定校验项（每轮必跑）
```bash
# 1. 钩子双向自测（3 拦截 + 2 放行，脚本内断言期望退出码；有失败返回非零）
bash .codebuddy/commands/hook-selftest.sh

# 2. settings.json 合法可解析
python -c "import json,sys;json.load(open('.codebuddy/settings.json',encoding='utf-8'));print('settings.json OK')"

# 3. harness 结构完整（入口、6 agents、10 skills、3 hooks、5 规范）
python -c "import os;need=['CODEBUDDY.md','.codebuddy/settings.json','.codebuddy/commands/harness-verify.md','docs/规范/requirements.md','docs/规范/db_schema.md','docs/规范/api_spec.md','docs/规范/agent_spec.md','docs/规范/rag_spec.md'];missing=[p for p in need if not os.path.exists(p)];print('missing:',missing or 'none')"
```

## 输出模板
```
任务来源：.codebuddy/memory/2026-11-13.md 第 N 条
验收口径：<原文>
[通过] guard_sql 拦截 DROP          证据：exit=2
[未通过] xxx                        证据：exit=0，期望 2
结论：未通过 1 项 → 更新 skills/xxx/SKILL.md 后复跑
```
