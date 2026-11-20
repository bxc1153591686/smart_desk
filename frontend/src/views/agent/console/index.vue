<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { restoreView, watchPersisted } from '@/composables/usePersistedView'
import { ElMessage } from 'element-plus'

import {
  agentApi,
  type AgentItem,
  type AgentRunResult,
  type ExecRecord,
  type ExecRecordDetail,
  type RunStats,
  type SpanItem,
} from '@/api/agent'
import { chatApi, type ChatModel } from '@/api/chat'
import { faqApi } from '@/api/faq'
import { usePagination } from '@/composables/usePagination'
import { formatTime } from '@/utils/format'

const STATUS: Record<string, { label: string; type: 'success' | 'warning' | 'danger' | 'info' }> = {
  success: { label: '成功', type: 'success' },
  need_input: { label: '需澄清', type: 'warning' },
  fail: { label: '失败', type: 'danger' },
}

/**
 * trace 链接复用同一个标签页：固定 window name，多次点击只刷新同一个 LangSmith 标签，
 * 不再每点一次堆一个新 tab（演示时连点十几次会把浏览器撑满）。
 */
function openTrace(url: string): void {
  // 不能用 noopener/noreferrer：带这两个标志时部分浏览器会为每个 name 新建浏览上下文，
  // 反而失去复用效果。目标是打开站外的 LangSmith 只读页面，保留 opener 的风险可接受。
  window.open(url, 'smartdesk-trace')
}

const agents = ref<AgentItem[]>([])
const stats = ref<RunStats | null>(null)
const filters = reactive(
  restoreView('console-filters', {
    agent_id: undefined as string | undefined,
    result_status: undefined as string | undefined,
  }),
)
// 筛选/试跑输入按账号记住：切走再回来 / F5 停在上次的状态
watchPersisted('console-filters', filters)

const { page, pageSize, total, rows, loading, load, reset } = usePagination<ExecRecord>((p, size) =>
  agentApi.execRecords({
    page: p,
    page_size: size,
    agent_id: filters.agent_id,
    result_status: filters.result_status,
  }),
)

async function refreshMeta(): Promise<void> {
  const [list, s] = await Promise.all([agentApi.list(), agentApi.stats()])
  agents.value = list
  stats.value = s
  if (!form.agent_id && list.length) form.agent_id = list.find((a) => a.enabled === 1)?.agent_id ?? list[0].agent_id
}

onMounted(async () => {
  await Promise.all([load(), refreshMeta(), loadModels()])
})

// ---------------- 试跑 ----------------
const form = reactive(restoreView('console-form', { agent_id: '', question: '', model: '' }))
watchPersisted('console-form', form)
const running = ref(false)
const result = ref<AgentRunResult | null>(null)

// FAQ 草稿落库：Agent 的 faq_propose 只产草稿不落库，必须在这里显式提交，
// 否则用户只能去候选页手工重录，来源事件也会丢。提交后带 source_event_ids 进候选复核。
const submittingDraft = ref<number | null>(null)
const submittedDrafts = ref<Set<number>>(new Set())

async function submitDraft(index: number): Promise<void> {
  const draft = result.value?.drafts[index]
  if (!draft || submittedDrafts.value.has(index)) return
  submittingDraft.value = index
  try {
    await faqApi.propose({
      title: draft.title,
      content: draft.content,
      source_event_ids: draft.source_event_ids,
    })
    submittedDrafts.value = new Set(submittedDrafts.value).add(index)
    ElMessage.success('已提交为 FAQ 候选，待主管在候选复核页复核生效')
  } catch (err) {
    ElMessage.error(`提交失败：${(err as Error).message || '请稍后重试'}`)
  } finally {
    submittingDraft.value = null
  }
}

// 可选模型来自模型服务配置（默认项置顶），与问答页同源。
// 试跑页只让选、不让填：填错模型名会直接导致本次运行失败，还要看报错才知道原因。
// 清单加载失败时降级为空，仍可用"默认"跑，不阻断试跑。
const modelOptions = ref<ChatModel[]>([])
async function loadModels(): Promise<void> {
  try {
    modelOptions.value = await chatApi.models()
  } catch {
    modelOptions.value = []
  }
}

const runnable = computed(() => agents.value.filter((a) => a.enabled === 1))

async function run(): Promise<void> {
  if (!form.agent_id) {
    ElMessage.warning('先选一个智能体')
    return
  }
  if (form.question.trim().length < 2) {
    ElMessage.warning('请输入要问的内容')
    return
  }
  running.value = true
  result.value = null
  submittedDrafts.value = new Set()
  try {
    result.value = await agentApi.run(form.agent_id, {
      question: form.question.trim(),
      model: form.model || undefined,
    })
    ElMessage.success(`运行完成：${result.value.result_status === 'success' ? '已生成结论' : '需澄清/未完成'}`)
    await Promise.all([reset(), refreshMeta()])
  } finally {
    running.value = false
  }
}

const EXAMPLES: Record<string, string> = {
  dispatch: '新来一张单：三楼打印机显示脱机，电源正常。这单该派给谁？',
  faq_draft: '把最近打印机脱机的有效处理记录整理成一条 FAQ 候选。',
  router: '帮我看看这周哪个组错分最多，有没有反复出现的问题？',
  rag_qa: 'VPN 客户端一直停在正在连接，怎么排查？',
  weekly: '出一份上周周报',
}

function pickExample(): void {
  form.question = EXAMPLES[form.agent_id] ?? ''
}

// ---------------- span 时间线 ----------------
/** 条形宽度按占总时长比例画，最短 2% 保证 0ms 的工具也能看见 */
function barWidth(span: SpanItem, totalMs: number): string {
  if (!totalMs) return '2%'
  return `${Math.max(2, Math.min(100, (span.cost_ms / totalMs) * 100))}%`
}

function barLeft(span: SpanItem, totalMs: number): string {
  if (!totalMs) return '0%'
  return `${Math.min(98, (span.start_ms / totalMs) * 100)}%`
}

const KIND_LABEL: Record<string, string> = {
  agent: '智能体',
  llm: '模型',
  tool: '工具',
  skill: '技能',
  node: '节点',
}

const KIND_COLOR: Record<string, string> = {
  agent: '#1f5fd6',
  llm: '#7a5af8',
  tool: '#0f9b8e',
  skill: '#d97706',
  node: '#4b5563',
}

// ---------------- 记录详情 ----------------
const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<ExecRecordDetail | null>(null)

async function openDetail(row: ExecRecord): Promise<void> {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await agentApi.execDetail(row.id)
  } finally {
    detailLoading.value = false
  }
}

const detailTotal = computed(() => {
  const spans = detail.value?.trace_spans ?? []
  return spans.reduce((max, s) => Math.max(max, s.start_ms + s.cost_ms), 0)
})
</script>

<template>
  <div class="sd-page console">
    <div class="stat-row">
      <div class="stat-card">
        <div class="stat-label">今日运行</div>
        <div class="stat-value">{{ stats?.today_runs ?? 0 }}</div>
        <div class="stat-sub">含试跑与业务调用</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">成功率</div>
        <div class="stat-value">{{ ((stats?.success_rate ?? 0) * 100).toFixed(0) }}%</div>
        <div class="stat-sub">需澄清不计入失败</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">平均耗时</div>
        <div class="stat-value">{{ ((stats?.avg_cost_ms ?? 0) / 1000).toFixed(1) }}s</div>
        <div class="stat-sub">单次运行端到端</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">工具调用</div>
        <div class="stat-value">{{ stats?.total_tool_calls ?? 0 }}</div>
        <div class="stat-sub">失败 {{ stats?.fail_count ?? 0 }} · 澄清 {{ stats?.need_input_count ?? 0 }}</div>
      </div>
    </div>

    <!-- 试跑 -->
    <div class="sd-card block">
      <div class="block-title">
        试跑
        <span class="muted">每次运行都会写执行记录；决策步骤在 LangSmith，本地只存 span 骨架</span>
      </div>
      <div class="run-bar">
        <el-select v-model="form.agent_id" style="width: 190px" placeholder="选智能体">
          <el-option
            v-for="a in agents"
            :key="a.agent_id"
            :label="`${a.name}（${a.enabled === 1 ? '启用' : '停用'}）`"
            :value="a.agent_id"
            :disabled="a.enabled === 0"
          />
        </el-select>
        <el-input
          v-model="form.question"
          type="textarea"
          :rows="1"
          :autosize="{ minRows: 1, maxRows: 4 }"
          placeholder="输入要问智能体的话"
          class="q-input"
          @keydown.enter.exact.prevent="run"
        />
        <el-select v-model="form.model" placeholder="默认模型" style="width: 150px" clearable>
          <el-option label="默认（跟随智能体配置）" value="" />
          <el-option
            v-for="m in modelOptions"
            :key="m.model_name"
            :label="`${m.display_name}（${m.provider}）`"
            :value="m.model_name"
          />
        </el-select>
        <el-button @click="pickExample">示例</el-button>
        <el-button type="primary" :loading="running" @click="run">
          {{ running ? '运行中…' : '运行' }}
        </el-button>
      </div>
      <div v-if="runnable.length === 0" class="muted empty-tip">
        没有启用的智能体：先到编排页启用。
      </div>

      <div v-if="running" class="running">
        <el-icon class="is-loading"><Loading /></el-icon>
        多轮工具调用通常需要 10~40 秒，请稍候…
      </div>

      <div v-if="result" class="result">
        <div class="result-head">
          <el-tag size="small" :type="STATUS[result.result_status]?.type ?? 'info'">
            {{ STATUS[result.result_status]?.label ?? result.result_status }}
          </el-tag>
          <span class="muted">{{ result.agent_name }}</span>
          <span class="muted">工具 {{ result.tool_calls }} 次 · {{ result.steps }} 步 · {{ (result.cost_ms / 1000).toFixed(1) }}s</span>
          <span v-if="result.skill" class="muted">路由：{{ result.skill }}（{{ result.confidence }}）</span>
          <div class="spacer" />
          <a v-if="result.trace_url" href="javascript:void(0)" class="trace-link" @click="openTrace(result.trace_url!)">查看 LangSmith</a>
          <span v-else class="muted mono">trace: {{ result.langsmith_run_id ?? '未接入' }}</span>
        </div>

        <div v-if="result.note" class="note">{{ result.note }}</div>

        <div v-if="result.plan.length" class="plan">
          <div class="plan-title">执行计划</div>
          <ol>
            <li v-for="(p, i) in result.plan" :key="i">{{ p }}</li>
          </ol>
        </div>

        <div class="answer">{{ result.answer }}</div>

        <div v-if="result.drafts.length" class="drafts">
          <div class="draft-title">
            待确认草稿（写工具只产草稿，提交后才进候选复核）
          </div>
          <div v-for="(d, i) in result.drafts" :key="i" class="draft">
            <div class="draft-name">{{ d.title }}</div>
            <div class="draft-body">{{ d.content }}</div>
            <div class="draft-foot">
              <span class="muted">
                <template v-if="d.source_event_ids?.length">来源 {{ d.source_event_ids.length }} 个工单事件</template>
                <template v-else>人工填报，无来源事件</template>
                · {{ d.confirm_hint }}
              </span>
              <el-button
                type="primary"
                size="small"
                :loading="submittingDraft === i"
                :disabled="submittedDrafts.has(i)"
                @click="submitDraft(i)"
              >
                {{ submittedDrafts.has(i) ? '已提交' : '提交为候选' }}
              </el-button>
            </div>
          </div>
        </div>

        <div class="spans">
          <div class="spans-title">步骤骨架</div>
          <div
            v-for="(s, i) in [...result.spans].sort((a, b) => a.start_ms - b.start_ms)"
            :key="i"
            class="span-row"
          >
            <span class="span-kind" :style="{ background: KIND_COLOR[s.kind] ?? '#8a94a6' }">
              {{ KIND_LABEL[s.kind] ?? s.kind }}
            </span>
            <span class="span-name mono" :class="{ err: s.status === 'error' }">{{ s.name }}</span>
            <span class="span-track">
              <span
                class="span-bar"
                :style="{
                  left: barLeft(s, result.cost_ms),
                  width: barWidth(s, result.cost_ms),
                  background: KIND_COLOR[s.kind] ?? '#8a94a6',
                }"
              />
            </span>
            <span class="span-ms">{{ s.cost_ms }}ms</span>
            <span class="span-detail muted">{{ s.detail }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 执行记录 -->
    <div class="sd-card block">
      <div class="block-title">执行记录</div>
      <div class="sd-toolbar">
        <el-select v-model="filters.agent_id" placeholder="全部智能体" clearable style="width: 170px">
          <el-option v-for="a in agents" :key="a.agent_id" :label="a.name" :value="a.agent_id" />
        </el-select>
        <el-select v-model="filters.result_status" placeholder="全部状态" clearable style="width: 140px">
          <el-option label="成功" value="success" />
          <el-option label="需澄清" value="need_input" />
          <el-option label="失败" value="fail" />
        </el-select>
        <el-button @click="reset">查询</el-button>
        <div class="spacer" />
        <span class="muted">近 90 天 {{ total }} 条</span>
      </div>

      <el-table v-loading="loading" :data="rows" stripe @row-click="openDetail">
        <el-table-column label="时间" width="140">
          <template #default="{ row }">
            <span class="muted">{{ formatTime(row.create_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="智能体" width="130">
          <template #default="{ row }">{{ row.agent_name }}</template>
        </el-table-column>
        <el-table-column prop="query" label="输入" min-width="240" show-overflow-tooltip />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="STATUS[row.result_status]?.type ?? 'info'">
              {{ STATUS[row.result_status]?.label ?? row.result_status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="工具/步数" width="100">
          <template #default="{ row }">
            <span class="nowrap">{{ row.tool_calls }} / {{ row.steps }}</span>
          </template>
        </el-table-column>
        <el-table-column label="耗时" width="86">
          <template #default="{ row }">
            <span class="nowrap">{{ ((row.cost_ms ?? 0) / 1000).toFixed(1) }}s</span>
          </template>
        </el-table-column>
        <el-table-column label="模型" width="130" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="muted mono">{{ row.model || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="trace" width="110">
          <template #default="{ row }">
            <a v-if="row.trace_url" href="javascript:void(0)" class="trace-link" @click.stop="openTrace(row.trace_url!)">
              打开
            </a>
            <span v-else class="muted mono">—</span>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="load"
          @size-change="load"
        />
      </div>
    </div>

    <!-- 详情抽屉 -->
    <el-drawer v-model="detailVisible" title="执行记录详情" size="560px">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <div class="detail-meta">
            <div><span class="muted">智能体</span> {{ detail.agent_name }}</div>
            <div><span class="muted">状态</span> {{ STATUS[detail.result_status]?.label }}</div>
            <div><span class="muted">模型</span> {{ detail.model }}</div>
            <div><span class="muted">耗时</span> {{ ((detail.cost_ms ?? 0) / 1000).toFixed(1) }}s</div>
            <div><span class="muted">工具</span> {{ detail.tool_calls }} 次 / {{ detail.steps }} 步</div>
            <div><span class="muted">时间</span> {{ formatTime(detail.create_at) }}</div>
          </div>

          <div class="detail-q">{{ detail.query }}</div>
          <div v-if="detail.error_msg" class="note">{{ detail.error_msg }}</div>

          <div class="spans">
            <div class="spans-title">
              步骤骨架
              <span class="muted">
                {{ detail.tracing_online ? '已接入 LangSmith' : '未接入 trace：决策内容不可回看' }}
              </span>
            </div>
            <div
              v-for="(s, i) in [...detail.trace_spans].sort((a, b) => a.start_ms - b.start_ms)"
              :key="i"
              class="span-row"
            >
              <span class="span-kind" :style="{ background: KIND_COLOR[s.kind] ?? '#8a94a6' }">
                {{ KIND_LABEL[s.kind] ?? s.kind }}
              </span>
              <span class="span-name mono" :class="{ err: s.status === 'error' }">{{ s.name }}</span>
              <span class="span-track">
                <span
                  class="span-bar"
                  :style="{
                    left: barLeft(s, detailTotal),
                    width: barWidth(s, detailTotal),
                    background: KIND_COLOR[s.kind] ?? '#8a94a6',
                  }"
                />
              </span>
              <span class="span-ms">{{ s.cost_ms }}ms</span>
            </div>
            <div v-if="!detail.trace_spans.length" class="muted">该记录没有 span（旧版本或运行前即失败）</div>
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.stat-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--sd-gap);
  margin-bottom: var(--sd-gap);
}

.stat-card {
  padding: 14px 16px;
  background: var(--sd-panel);
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius-lg);
}

.stat-label {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.stat-value {
  margin: 4px 0 2px;
  font-size: 24px;
  font-weight: 600;
}

.stat-sub {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.block {
  padding: 14px 16px;
  margin-bottom: var(--sd-gap);
}

.block-title {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
  font-size: 13px;
  font-weight: 600;
}

.muted {
  font-size: 12px;
  font-weight: 400;
  color: var(--sd-text-sub);
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
}

.run-bar {
  display: flex;
  gap: 8px;
  align-items: flex-start;
}

.q-input {
  flex: 1;
}

.spacer {
  flex: 1;
}

.empty-tip {
  margin-top: 8px;
}

.running {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-top: 12px;
  font-size: 13px;
  color: var(--sd-primary);
}

.result {
  padding: 12px 14px;
  margin-top: 12px;
  background: #fbfcfe;
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
}

.result-head {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 8px;
}

.trace-link {
  font-size: 12px;
  color: var(--sd-primary);
  text-decoration: none;
}

.note {
  padding: 8px 10px;
  margin-bottom: 8px;
  font-size: 12px;
  color: #b45309;
  background: #fff8eb;
  border: 1px solid #fde3b8;
  border-radius: 6px;
}

.plan {
  padding: 8px 12px;
  margin-bottom: 8px;
  font-size: 12px;
  background: #fff;
  border: 1px dashed var(--sd-border);
  border-radius: 6px;
}

.plan-title {
  margin-bottom: 4px;
  font-weight: 600;
}

.plan ol {
  padding-left: 18px;
  margin: 0;
  line-height: 1.7;
  color: var(--sd-text-sub);
}

.answer {
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.8;
  white-space: pre-wrap;
  background: #fff;
  border: 1px solid var(--sd-border);
  border-radius: 6px;
}

.drafts {
  margin-top: 10px;
}

.draft-title {
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: #b45309;
}

.draft {
  padding: 10px 12px;
  background: #fffdf7;
  border: 1px solid #fde3b8;
  border-radius: 6px;
}

.draft-name {
  font-weight: 600;
}

.draft-body {
  margin: 4px 0;
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
}

.draft-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 11px;
}

.spans {
  margin-top: 12px;
}

.spans-title {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
}

.span-row {
  display: grid;
  grid-template-columns: 54px 190px 1fr 62px;
  gap: 8px;
  align-items: center;
  padding: 3px 0;
  font-size: 12px;
}

.span-kind {
  padding: 1px 0;
  font-size: 11px;
  color: #fff;
  text-align: center;
  border-radius: 4px;
}

.span-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.span-name.err {
  color: var(--sd-danger);
}

.span-track {
  position: relative;
  height: 8px;
  background: #eef1f6;
  border-radius: 4px;
}

.span-bar {
  position: absolute;
  top: 0;
  height: 8px;
  border-radius: 4px;
  opacity: 0.85;
}

.span-ms {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  color: var(--sd-text-sub);
  text-align: right;
}

.span-detail {
  grid-column: 2 / -1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sd-toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
}

.nowrap {
  white-space: nowrap;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding: 10px 0 6px;
}

.detail-meta {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px 12px;
  margin-bottom: 10px;
  font-size: 13px;
}

.detail-q {
  padding: 8px 10px;
  margin-bottom: 10px;
  font-size: 13px;
  background: #f7f9fc;
  border-radius: 6px;
}
</style>
