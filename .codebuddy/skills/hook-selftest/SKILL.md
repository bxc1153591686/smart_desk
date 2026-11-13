---
name: hook-selftest
description: PreToolUse 钩子改动后的双向自测规范（正向必须 exit=2、反向必须 exit=0），要求在 Git Bash 跑且解析失败必须留痕。
source: 新增（2026-11-13 钩子 BOM 静默放行事故后沉淀）
status: 在用
---

# hook-selftest — 钩子双向自测

## 作用
防止钩子被"修成死的"（什么都拦不住）或被"修成过宽"（正常操作全挡）。钩子是 harness 唯一不可绕过的硬层，
它失效时**不会报错**，只会安静地放行——所以必须靠双向往返用例证明它活着且不越界。

## 使用时机
- 修改任何 `.codebuddy/hooks/*.py` 之后（无例外，含"只改注释"）
- 修改 `.codebuddy/settings.json` 的 hooks 注册或 matcher 之后
- 在真实 CodeBuddy 会话中怀疑钩子没触发时
- 交付验收、`/harness-verify` 复跑时

## 检查项
1. **双向自测**：正向用例必须 exit=2（如 `mysql -e "DROP TABLE ..."`、`"user_name": raw_name`、`faq_propose(payload)`），
   反向用例必须 exit=0（如 `uv run pytest -q`、`"user_name": mask(raw_name)`）。正反各不得少于两条。
2. **必须在 Git Bash 跑**：PowerShell 管道会给 stdin 写双重 UTF-8 BOM，使 JSON 解析失败、钩子静默放行，
   结果失真。命令模板见 `.codebuddy/commands/harness-verify.md`。
3. **解析失败必须留痕**：stderr 输出「hook 输入解析失败：<原因>」后按放行处理（exit 0）。
   禁止 `except: return 0` 式静默放行——那是本组件最坏的失败模式。
4. 任一用例改动后，五条（及以上）**全部重跑**，不许只跑改动那条。
5. 输入读取统一 `utf-8-sig` + 循环剥离残留 `\ufeff`（单次 `replace` 不够，BOM 可能叠加多层）。
6. 钩子固定用系统 Python（3.12，仅标准库）直跑，不改用 `uv run python`：每次工具调用拉 uv 环境代价过大，
   且钩子必须独立于项目环境。
7. 拦截原因写清"违反哪条规则 + 正确做法"，只写"拦截"两字等于没写。
8. 自测脚本用临时目录的 `.sh` 文件，不往仓库里塞测试脚本；结果（含退出码）追加到当日日志。
