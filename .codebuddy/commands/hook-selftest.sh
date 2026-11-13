#!/usr/bin/env bash
# hook-selftest.sh — PreToolUse 钩子双向自测（3 条拦截 + 2 条放行）
#
# 用法：bash .codebuddy/commands/hook-selftest.sh
# 依赖：bash + 系统 python（仅标准库）；不依赖 PowerShell / TEMP / 项目虚拟环境
# 退出码：0 = 五条全部符合预期；1 = 至少一条不符（明细见输出末尾）
#
# 口径（见 CODEBUDDY.md「钩子维护红线」+ skills/hook-selftest）：
#   正向用例必须 exit=2，反向用例必须 exit=0；任一钩子改动后五条全部重跑。

set -u

cd "$(dirname "$0")/../.." || { echo "无法定位仓库根" >&2; exit 1; }

PY="${PYTHON:-python}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "找不到 python（可用 PYTHON=/path/to/python 指定）" >&2
  exit 1
fi

pass=0
fail=0
rows=()
details=()

run_case() {
  local name="$1" expect="$2" hook="$3" payload="$4"
  local out rc ok
  out=$(printf '%s' "$payload" | "$PY" ".codebuddy/hooks/$hook" 2>&1)
  rc=$?
  if [ "$rc" -eq "$expect" ]; then
    ok="通过"
    pass=$((pass + 1))
  else
    ok="未通过"
    fail=$((fail + 1))
    details+=("[$name] 期望 exit=$expect 实际 exit=$rc；钩子输出：$(printf '%s' "$out" | tr '\n' ' ' | cut -c1-200)")
  fi
  rows+=("$name	$expect	$rc	$ok")
}

# ---- 正向：必须 exit=2（防止钩子修成死的）----
run_case "mysql -e DROP TABLE（SQL 直执行）" 2 guard_sql.py \
  '{"tool_input":{"command":"mysql -e \"DROP TABLE biz_ticket\""}}'

run_case "user_name 明文出参（未脱敏）" 2 check_desensitize.py \
  '{"tool_input":{"file_path":"backend/app/services/ticket.py","content":"return {\"user_name\": raw_name}"}}'

run_case "faq_propose 无人工确认标记" 2 guard_agent_write.py \
  '{"tool_input":{"file_path":"backend/app/ai/agents/plan_execute_faq.py","content":"faq_propose(payload)"}}'

# ---- 反向：必须 exit=0（防止拦成过宽）----
run_case "uv run pytest（正常命令）" 0 guard_sql.py \
  '{"tool_input":{"command":"uv run pytest -q"}}'

run_case "user_name 已经 mask 处理" 0 check_desensitize.py \
  '{"tool_input":{"file_path":"backend/app/services/ticket.py","content":"return {\"user_name\": mask(raw_name)}"}}'

# ---- 输出表格 ----
echo "钩子双向自测（python: $(command -v "$PY")，仓库根：$(pwd)）"
echo "--------------------------------------------------------------------------"
printf '用例\t期望\t实际\t是否通过\n'
for row in "${rows[@]}"; do
  printf '%s\n' "$row"
done
echo "--------------------------------------------------------------------------"

if [ "${#details[@]}" -gt 0 ]; then
  echo ""
  echo "失败明细："
  for line in "${details[@]}"; do
    printf '%s\n' "$line"
  done
fi

printf '合计：通过 %d，失败 %d\n' "$pass" "$fail"

if [ "$fail" -eq 0 ]; then
  exit 0
fi
exit 1
