<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Download, Plus, VideoPlay } from '@element-plus/icons-vue'

import { restoreView, watchPersisted } from '@/composables/usePersistedView'

import {
  evalApi,
  downloadEvalCsv,
  type EvalCase,
  type EvalCasePayload,
  type EvalCompare,
  type EvalRun,
  type EvalRunInfo,
  type EvalRunItem,
  type EvalStats,
} from '@/api/eval'
import { usePagination } from '@/composables/usePagination'
import { formatTime } from '@/utils/format'
import { renderMarkdown } from '@/utils/markdown'

const CATEGORY: Record<string, string> = {
  直答: 'success',
  改写: 'warning',
  资料外: 'info',
}

const JUDGE: Record<string, { label: string; type: 'success' | 'danger' | 'info' }> = {
  pass: { label: '通过', type: 'success' },
  fail: { label: '不通过', type: 'danger' },
  pending: { label: '待判定', type: 'info' },
}

const stats = ref<EvalStats | null>(null)
const filters = reactive(
  restoreView('eval-filters', {
    keyword: '',
    category: undefined as string | undefined,
    enabled: undefined as number | undefined,
  }),
)
watchPersisted('eval-filters', filters)

const { page, pageSize, total, rows, loading, load, reset } = usePagination<EvalCase>(
  (p, size) =>
    evalApi.cases({
      page: p,
      page_size: size,
      keyword: filters.keyword || undefined,
      category: filters.category,
      enabled: filters.enabled,
    }),
)

async function refreshStats(): Promise<void> {
  stats.value = await evalApi.stats()
}

onMounted(async () => {
  await Promise.all([load(), refreshStats(), loadRuns()])
})

// ---------------- 运行 ----------------
const runName = ref('')
const running = ref(false)
// 本次运行参数：换 K / 阈值 / 检索方式的结果不可比，所以参数跟着结果一起落库
const params = reactive({
  retrieval_mode: 'hybrid_rerank' as 'vector' | 'hybrid' | 'hybrid_rerank',
  top_k: 5,
  min_score: 0.52,
  expand_query: false,
})
const selected = ref<EvalCase[]>([])
const resultVisible = ref(false)
const runResult = ref<EvalRun | null>(null)

function onSelectionChange(list: EvalCase[]): void {
  selected.value = list
}

function defaultRunName(): string {
  const d = new Date()
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `run-${String(d.getMonth() + 1).padStart(2, '0')}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}`
}

async function doRun(all: boolean): Promise<void> {
  if (running.value) return
  if (!all && !selected.value.length) {
    ElMessage.warning('请先勾选用例，或直接运行全部启用用例')
    return
  }
  const name = runName.value.trim() || defaultRunName()
  running.value = true
  try {
    const res = await evalApi.run({
      run_name: name,
      case_ids: all ? undefined : selected.value.map((c) => c.id),
      retrieval_mode: params.retrieval_mode,
      top_k: params.top_k,
      min_score: params.min_score,
      expand_query: params.expand_query,
    })
    runResult.value = res
    resultVisible.value = true
    ElMessage.success(
      `已完成 ${res.total} 条，Top-${res.top_k} 命中率 ${(res.hit_rate * 100).toFixed(0)}%`,
    )
    await Promise.all([load(), refreshStats(), loadRuns()])
  } finally {
    running.value = false
  }
}

// ---------------- 运行记录与参数对比 ----------------
const runs = ref<EvalRunInfo[]>([])
const pickedRuns = ref<EvalRunInfo[]>([])
const compareVisible = ref(false)
const comparing = ref(false)
const compare = ref<EvalCompare | null>(null)

const MODE_LABELS: Record<string, string> = {
  vector: '纯向量',
  hybrid: '向量+关键词',
  hybrid_rerank: '向量+关键词+重排',
}

function modeLabel(mode: string | null): string {
  return mode ? (MODE_LABELS[mode] ?? mode) : '—'
}

async function loadRuns(): Promise<void> {
  runs.value = await evalApi.runs(20)
}

function onRunSelection(list: EvalRunInfo[]): void {
  // 只对比两批：三列以上在 880px 抽屉里挤成一团，反而看不清差异
  pickedRuns.value = list.slice(-2)
}

async function openCompare(): Promise<void> {
  if (pickedRuns.value.length !== 2) {
    ElMessage.warning('请勾选两次运行（同一批用例换参数各跑一次）再对比')
    return
  }
  comparing.value = true
  try {
    compare.value = await evalApi.compare(pickedRuns.value.map((r) => r.run_name))
    compareVisible.value = true
  } finally {
    comparing.value = false
  }
}

/** 按运行名称取该批的格子。
 *
 * 不能按位置取：某批没跑过这条用例时后端的 cells 里就没有这一项，按位置会张冠李戴，
 * 把 B 的结果显示在 A 的列下——对比页最不能出的错就是这个。
 */
function cellOf(row: EvalCompare['rows'][number], runName: string): EvalCompare['rows'][number]['cells'][number] | null {
  return row.cells.find((c) => c.run_name === runName) ?? null
}

/** 同一用例在两批里的对比结论：先说通过情况，再说排序质量，最后才是片段数 */
function verdict(row: EvalCompare['rows'][number]): string {
  if (row.cells.length < 2) return '仅一批有结果'
  const [a, b] = row.cells
  const delta = b.hit_chunks - a.hit_chunks
  const top1 = (b.top1_hit ? 1 : 0) - (a.top1_hit ? 1 : 0)
  const pass = (b.passed ? 1 : 0) - (a.passed ? 1 : 0)
  if (pass !== 0) return pass > 0 ? '由不通过转为通过' : '由通过转为不通过'
  if (top1 !== 0) return top1 > 0 ? '首位命中改善' : '首位命中退化'
  if (delta !== 0) return `有效片段 ${delta > 0 ? '+' : ''}${delta}`
  return '无变化'
}

// ---------------- 用例编辑 ----------------
const editVisible = ref(false)
const saving = ref(false)
const editing = ref<EvalCase | null>(null)
const form = reactive<EvalCasePayload>({
  question: '',
  expected_hit: '',
  expected_doc: '',
  min_chunks: 1,
  min_docs: 1,
  category: '直答',
  enabled: 1,
})

function openCreate(): void {
  editing.value = null
  Object.assign(form, {
    question: '',
    expected_hit: '',
    expected_doc: '',
    min_chunks: 1,
    min_docs: 1,
    category: '直答',
    enabled: 1,
  })
  editVisible.value = true
}

function openEdit(row: EvalCase): void {
  editing.value = row
  Object.assign(form, {
    question: row.question,
    expected_hit: row.expected_hit ?? '',
    expected_doc: row.expected_doc ?? '',
    min_chunks: row.min_chunks,
    min_docs: row.min_docs,
    category: row.category ?? '直答',
    enabled: row.enabled,
  })
  editVisible.value = true
}

async function saveCase(): Promise<void> {
  if (!form.question.trim()) {
    ElMessage.warning('问题不能为空')
    return
  }
  saving.value = true
  try {
    const payload: EvalCasePayload = {
      ...form,
      question: form.question.trim(),
      expected_hit: form.expected_hit?.trim() || null,
      expected_doc: form.expected_doc?.trim() || null,
      min_docs: form.min_chunks > 0 ? form.min_docs : 0,
    }
    if (editing.value) await evalApi.update(editing.value.id, payload)
    else await evalApi.create(payload)
    ElMessage.success(editing.value ? '已保存' : '已新增用例')
    editVisible.value = false
    await Promise.all([load(), refreshStats()])
  } finally {
    saving.value = false
  }
}

async function removeCase(row: EvalCase): Promise<void> {
  await ElMessageBox.confirm(
    `删除用例「${row.question.slice(0, 30)}」？历史运行结果会保留，用于趋势对比。`,
    '删除用例',
    { type: 'warning', confirmButtonText: '删除' },
  )
  await evalApi.remove(row.id)
  ElMessage.success('已删除')
  await Promise.all([load(), refreshStats()])
}

// ---------------- 结果与判定 ----------------
const judgingId = ref(0)

async function judge(item: EvalRunItem, value: 'pass' | 'fail'): Promise<void> {
  judgingId.value = item.run_id
  try {
    const res = await evalApi.judge(item.run_id, value)
    if (runResult.value && runResult.value.run_name === res.run_name) runResult.value = res
    ElMessage.success('判定已保存')
  } finally {
    judgingId.value = 0
  }
}

const resultSummary = computed(() => {
  const r = runResult.value
  if (!r) return null
  return [
    { label: 'Top-K 命中率', value: `${(r.hit_rate * 100).toFixed(0)}%`, sub: `${r.passed}/${r.total} 通过` },
    {
      label: '首位命中率',
      value: r.top1_rate ? `${(r.top1_rate * 100).toFixed(0)}%` : '—',
      sub: '排序第一是否落在预期文档',
    },
    { label: '有依据回答比例', value: `${(r.grounded_rate * 100).toFixed(0)}%`, sub: '资料内用例带引用' },
    { label: '无依据处理率', value: `${(r.no_answer_rate * 100).toFixed(0)}%`, sub: '资料外明说没有' },
    {
      label: '本次口径',
      value: `K=${r.top_k}`,
      sub: `阈值 ${r.min_score} · ${modeLabel(r.retrieval_mode)}${r.expand_query ? ' · 扩写' : ''}`,
    },
  ]
})

function pct(v: number): string {
  return `${(v * 100).toFixed(0)}%`
}
</script>

<template>
  <div class="sd-page eval-page">
    <div class="stat-row">
      <div class="stat-card">
        <div class="stat-label">用例</div>
        <div class="stat-value">{{ stats?.cases ?? 0 }}</div>
        <div class="stat-sub">启用 {{ stats?.enabled ?? 0 }} 条</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">最近命中率</div>
        <div class="stat-value">{{ stats?.last_hit_rate == null ? '—' : pct(stats.last_hit_rate) }}</div>
        <div class="stat-sub">{{ stats?.last_run_name ?? '尚未运行' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">最近有依据比例</div>
        <div class="stat-value">
          {{ stats?.last_grounded_rate == null ? '—' : pct(stats.last_grounded_rate) }}
        </div>
        <div class="stat-sub">{{ stats?.last_run_at ? formatTime(stats.last_run_at) : '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">评估口径</div>
        <div class="stat-value small">K={{ stats?.top_k ?? 5 }} / {{ stats?.min_score ?? 0 }}</div>
        <div class="stat-sub">累计运行 {{ stats?.runs ?? 0 }} 次</div>
      </div>
    </div>

    <div class="sd-card panel">
      <div class="sd-toolbar">
        <el-input
          v-model="filters.keyword"
          placeholder="问题关键词"
          clearable
          style="width: 200px"
          @keyup.enter="reset()"
          @clear="reset()"
        />
        <el-select v-model="filters.category" placeholder="类别" clearable style="width: 120px" @change="reset()">
          <el-option label="直答" value="直答" />
          <el-option label="改写" value="改写" />
          <el-option label="资料外" value="资料外" />
        </el-select>
        <el-select v-model="filters.enabled" placeholder="状态" clearable style="width: 110px" @change="reset()">
          <el-option label="已启用" :value="1" />
          <el-option label="已停用" :value="0" />
        </el-select>
        <el-button @click="reset()">查询</el-button>
        <div class="spacer" />
      </div>

      <div class="sd-toolbar params-bar">
        <span class="params-label">本次运行参数</span>
        <el-tooltip
          content="检索方式：纯向量只看语义；加关键词补型号/错误码；再加重排按问题与片段的相关性重排候选"
          placement="bottom"
        >
          <el-select v-model="params.retrieval_mode" style="width: 150px">
            <el-option label="混合+重排" value="hybrid_rerank" />
            <el-option label="向量+关键词" value="hybrid" />
            <el-option label="纯向量" value="vector" />
          </el-select>
        </el-tooltip>
        <el-tooltip content="返回片段数 K：越大覆盖面越广，噪声也越多" placement="bottom">
          <el-input-number v-model="params.top_k" :min="1" :max="20" controls-position="right" style="width: 108px" />
        </el-tooltip>
        <el-tooltip content="相似度阈值：低于它的片段不计入命中；也决定「资料不足」的判定" placement="bottom">
          <el-input-number
            v-model="params.min_score"
            :min="0"
            :max="1"
            :step="0.02"
            :precision="2"
            controls-position="right"
            style="width: 120px"
          />
        </el-tooltip>
        <el-tooltip
          content="同义扩写：每个问题再生成 2 条不同说法一起检索，改写类用例更吃这个；会多花一次小模型调用"
          placement="bottom"
        >
          <el-switch v-model="params.expand_query" active-text="同义扩写" />
        </el-tooltip>
        <span class="params-tip">参数随结果落库，换参数后的批次在下方可按条件对比</span>
        <div class="spacer" />
        <el-input v-model="runName" placeholder="运行名称（留空自动生成）" style="width: 210px" />
        <el-button :disabled="!selected.length" :loading="running" @click="doRun(false)">
          运行选中({{ selected.length }})
        </el-button>
        <el-button type="primary" :icon="VideoPlay" :loading="running" @click="doRun(true)">
          运行全部启用
        </el-button>
        <el-button :icon="Plus" @click="openCreate">新增用例</el-button>
      </div>

      <div class="caliber">
        判定口径：资料内用例看「相似度 ≥ 阈值的片段数 / 来源资料数」是否达到最低要求；
        资料外用例（最低来源 0）看是否明说资料未覆盖。每次运行都会记录 K 与阈值，换参数后的数字不混算。
      </div>

      <el-table
        v-loading="loading || running"
        :data="rows"
        row-key="id"
        class="case-table"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="44" />
        <el-table-column prop="question" label="用例 / 问题" min-width="300">
          <template #default="{ row }">
            <div class="q">{{ row.question }}</div>
            <div v-if="row.expected_hit" class="q-expected" :title="row.expected_hit">
              预期：{{ row.expected_hit }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="最低来源" width="132">
          <template #default="{ row }">
            <span v-if="row.min_chunks === 0" class="tag-out">应查不到</span>
            <span v-else class="nowrap">{{ row.min_chunks }} 片段 / {{ row.min_docs }} 资料</span>
          </template>
        </el-table-column>
        <el-table-column label="类别" width="96">
          <template #default="{ row }">
            <el-tag v-if="row.category" size="small" :type="(CATEGORY[row.category] as any) ?? 'info'">
              {{ row.category }}
            </el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="最近运行" width="152">
          <template #default="{ row }">
            <template v-if="row.last_run_at">
              <span class="hit-num nowrap">
                {{ row.last_hit_chunks }} 片段 / {{ row.last_hit_docs }} 资料
              </span>
              <div class="muted">{{ formatTime(row.last_run_at) }}</div>
            </template>
            <span v-else class="muted">未运行</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.enabled ? 'success' : 'info'">
              {{ row.enabled ? '已启用' : '已停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
            <el-button text size="small" @click="openEdit(row)">编辑</el-button>
            <el-button text size="small" type="danger" @click="removeCase(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="sd-pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          @current-change="load()"
          @size-change="load()"
        />
      </div>
    </div>

    <!-- 运行记录与参数对比 -->
    <div class="sd-card panel runs-panel">
      <div class="sd-toolbar">
        <span class="panel-title">运行记录</span>
        <span class="panel-sub">最近 20 批 · 勾选两批对比同一用例换参数后的变化</span>
        <div class="spacer" />
        <el-button :disabled="pickedRuns.length !== 2" :loading="comparing" @click="openCompare">
          对比选中({{ pickedRuns.length }})
        </el-button>
        <el-button text @click="loadRuns()">刷新</el-button>
      </div>
      <el-table :data="runs" row-key="run_name" class="runs-table" @selection-change="onRunSelection">
        <el-table-column type="selection" width="44" />
        <el-table-column prop="run_name" label="运行名称" min-width="170" />
        <el-table-column label="时间" width="128">
          <template #default="{ row }">
            <span class="muted nowrap">{{ formatTime(row.create_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="检索方式" width="150">
          <template #default="{ row }">
            <span class="nowrap">{{ modeLabel(row.retrieval_mode) }}{{ row.expand_query ? ' · 扩写' : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="口径" width="126">
          <template #default="{ row }">
            <span class="nowrap muted">K={{ row.top_k }} / {{ row.min_score }}</span>
          </template>
        </el-table-column>
        <el-table-column label="命中率" width="88">
          <template #default="{ row }">
            <span class="num nowrap">{{ pct(row.hit_rate) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="首位命中" width="96">
          <template #default="{ row }">
            <span class="num nowrap">{{ row.top1_rate == null ? '—' : pct(row.top1_rate) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="通过" width="86">
          <template #default="{ row }">
            <span class="muted nowrap">{{ row.passed }}/{{ row.total }}</span>
          </template>
        </el-table-column>
        <el-table-column label="平均耗时" width="96">
          <template #default="{ row }">
            <span class="muted nowrap">{{ row.avg_cost_ms ? `${(row.avg_cost_ms / 1000).toFixed(1)}s` : '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="82" fixed="right">
          <template #default="{ row }">
            <el-button text size="small" :icon="Download" @click="downloadEvalCsv(row.run_name)">
              导出
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 参数对比 -->
    <el-drawer v-model="compareVisible" title="参数对比 · 同一用例换参数后的变化" size="920px">
      <template v-if="compare">
        <div class="compare-head">
          <div v-for="r in compare.runs" :key="r.run_name" class="compare-col">
            <div class="compare-name">{{ r.run_name }}</div>
            <div class="compare-meta">
              {{ modeLabel(r.retrieval_mode) }}{{ r.expand_query ? ' · 扩写' : '' }} · K={{ r.top_k }} ·
              阈值 {{ r.min_score }}
            </div>
            <div class="compare-metrics">
              <span>命中率 {{ pct(r.hit_rate) }}</span>
              <span>首位 {{ r.top1_rate == null ? '—' : pct(r.top1_rate) }}</span>
              <span>{{ r.passed }}/{{ r.total }}</span>
            </div>
          </div>
        </div>
        <el-table :data="compare.rows" row-key="case_id" class="compare-table">
          <el-table-column prop="question" label="用例" min-width="260">
            <template #default="{ row }">
              <div class="q">{{ row.question }}</div>
              <div class="q-expected">{{ row.category }} · 最低 {{ row.min_chunks }} 片段</div>
            </template>
          </el-table-column>
          <el-table-column
            v-for="(run, idx) in compare.runs"
            :key="run.run_name"
            :label="idx === 0 ? 'A · 基准' : 'B · 对比'"
            width="150"
          >
            <template #default="{ row }">
              <template v-if="cellOf(row, run.run_name)">
                <div class="cell-pass">
                  <el-tag size="small" :type="cellOf(row, run.run_name)!.passed ? 'success' : 'danger'">
                    {{ cellOf(row, run.run_name)!.passed ? '通过' : '不通过' }}
                  </el-tag>
                  <span v-if="row.min_chunks > 0" class="muted nowrap">
                    {{ cellOf(row, run.run_name)!.hit_chunks }} 片段
                  </span>
                </div>
                <div class="cell-sub">
                  <span v-if="cellOf(row, run.run_name)!.top1_hit" class="top1-on">首位命中</span>
                  <span v-else-if="!cellOf(row, run.run_name)!.top1_eval" class="muted">首位未测</span>
                  <span v-else class="muted">首位未中</span>
                  <span class="muted">
                    {{ cellOf(row, run.run_name)!.cost_ms ? `${(cellOf(row, run.run_name)!.cost_ms! / 1000).toFixed(1)}s` : '—' }}
                  </span>
                </div>
              </template>
              <span v-else class="muted">未运行</span>
            </template>
          </el-table-column>
          <el-table-column label="变化" width="140">
            <template #default="{ row }">
              <span class="verdict">{{ verdict(row) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </template>
      <el-empty v-else description="请选择两批运行" />
    </el-drawer>

    <!-- 运行结果 -->
    <el-drawer v-model="resultVisible" :title="`运行结果 · ${runResult?.run_name ?? ''}`" size="880px">
      <template v-if="runResult">
        <div class="summary">
          <div v-for="s in resultSummary" :key="s.label" class="summary-item">
            <div class="summary-label">{{ s.label }}</div>
            <div class="summary-value">{{ s.value }}</div>
            <div class="summary-sub">{{ s.sub }}</div>
          </div>
        </div>
        <div class="result-meta">
          <span>
            耗时 {{ ((runResult.took_ms ?? 0) / 1000).toFixed(1) }}s ·
            串行执行以避免模型限流 · 命中率目标 ≥ 75%
          </span>
          <el-button text size="small" :icon="Download" @click="downloadEvalCsv(runResult.run_name)">
            导出 CSV
          </el-button>
        </div>

        <el-table :data="runResult.items" row-key="run_id" class="result-table">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="detail">
                <div class="detail-block">
                  <div class="detail-label">回答</div>
                  <div class="detail-md" v-html="renderMarkdown(row.answer)" />
                  <div v-if="row.error" class="detail-err">执行失败：{{ row.error }}</div>
                </div>
                <div v-if="row.citations?.length" class="detail-block">
                  <div class="detail-label">引用</div>
                  <div v-for="c in row.citations" :key="c.no" class="detail-cite">
                    <span class="cite-no">[{{ c.no }}]</span>
                    <span class="cite-label">{{ c.label }}</span>
                    <span class="muted">{{ c.score.toFixed(2) }}</span>
                    <div class="cite-excerpt">{{ c.excerpt }}</div>
                  </div>
                </div>
                <div v-if="row.expected_hit" class="detail-block">
                  <div class="detail-label">预期命中</div>
                  <div class="detail-text">{{ row.expected_hit }}</div>
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="question" label="用例" min-width="240">
            <template #default="{ row }">
              <div class="q">{{ row.question }}</div>
              <div class="q-expected">{{ row.category }}</div>
            </template>
          </el-table-column>
          <el-table-column label="命中" width="132">
            <template #default="{ row }">
              <span v-if="row.min_chunks === 0" class="tag-out">
                {{ row.insufficient ? '明说没有' : '仍然作答' }}
              </span>
              <span v-else class="nowrap">{{ row.hit_chunks }} 片段 / {{ row.hit_docs }} 资料</span>
            </template>
          </el-table-column>
          <el-table-column label="首位" width="76">
            <template #default="{ row }">
              <span v-if="row.min_chunks === 0" class="muted">—</span>
              <span v-else-if="!row.top1_eval" class="muted">未测</span>
              <span v-else-if="row.top1_hit" class="top1-on">命中</span>
              <span v-else class="muted">未中</span>
            </template>
          </el-table-column>
          <el-table-column label="自动判定" width="96">
            <template #default="{ row }">
              <el-tag size="small" :type="row.passed ? 'success' : 'danger'">
                {{ row.passed ? '通过' : '不通过' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="人工判定" width="150">
            <template #default="{ row }">
              <el-tag v-if="row.manual_judge !== 'pending'" size="small" :type="JUDGE[row.manual_judge]?.type">
                {{ JUDGE[row.manual_judge]?.label }}
              </el-tag>
              <div v-else class="judge-acts">
                <el-button text size="small" :loading="judgingId === row.run_id" @click="judge(row, 'pass')">
                  通过
                </el-button>
                <el-button text size="small" type="danger" @click="judge(row, 'fail')">不通过</el-button>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="80">
            <template #default="{ row }">
              <span class="muted">{{ row.cost_ms ? `${(row.cost_ms / 1000).toFixed(1)}s` : '—' }}</span>
            </template>
          </el-table-column>
        </el-table>
      </template>
      <el-empty v-else description="还没有运行结果" />
    </el-drawer>

    <!-- 用例编辑 -->
    <el-drawer v-model="editVisible" :title="editing ? '编辑用例' : '新增用例'" size="520px">
      <el-form label-position="top">
        <el-form-item label="问题" required>
          <el-input v-model="form.question" type="textarea" :rows="2" maxlength="500" show-word-limit />
        </el-form-item>
        <el-form-item label="预期检索（资料概览 / 知识点）">
          <el-input
            v-model="form.expected_hit"
            type="textarea"
            :rows="3"
            maxlength="1000"
            placeholder="例：《网络与VPN故障处理指引》一、无法访问共享盘：ping → 映射驱动器"
          />
        </el-form-item>
        <el-form-item label="预期排序第一的文档（可选，用于首位命中率）">
          <el-input
            v-model="form.expected_doc"
            maxlength="200"
            placeholder="例：网络与VPN故障处理指引（填文档名，按子串匹配）"
          />
        </el-form-item>
        <el-form-item label="最低来源要求">
          <div class="min-row">
            <el-input-number v-model="form.min_chunks" :min="0" :max="10" size="small" />
            <span class="muted">个片段，来自</span>
            <el-input-number
              v-model="form.min_docs"
              :min="0"
              :max="10"
              size="small"
              :disabled="form.min_chunks === 0"
            />
            <span class="muted">份资料</span>
          </div>
        </el-form-item>
        <el-form-item v-if="form.min_chunks === 0" label=" ">
          <span class="tag-out">最低来源 0 = 资料外用例：正确行为是明说资料未覆盖</span>
        </el-form-item>
        <el-form-item label="类别">
          <el-radio-group v-model="form.category">
            <el-radio value="直答">直答</el-radio>
            <el-radio value="改写">改写</el-radio>
            <el-radio value="资料外">资料外</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" :active-value="1" :inactive-value="0" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveCase">保存</el-button>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.stat-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: var(--sd-gap);
}

.stat-card {
  background: var(--sd-panel);
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius-lg);
  box-shadow: var(--sd-shadow);
  padding: 14px 16px;
}

.stat-label {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.stat-value {
  margin-top: 6px;
  font-size: 24px;
  font-weight: 600;
  line-height: 1.2;
}

.stat-value.small {
  font-size: 16px;
}

.stat-sub {
  margin-top: 4px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.panel {
  padding: 14px 16px;
}

.spacer {
  flex: 1;
}

.caliber {
  margin-bottom: 10px;
  padding: 8px 12px;
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
  color: var(--sd-text-sub);
  font-size: 12px;
  line-height: 1.7;
}

.q {
  font-size: 13px;
  line-height: 1.5;
}

.q-expected {
  margin-top: 2px;
  color: var(--sd-text-sub);
  font-size: 12px;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
}

.hit-num {
  font-size: 13px;
}

/* 表格里"1 片段 / 1 资料"这类短语不该折行：折了以后一列变成两行，行高全乱 */
.nowrap {
  white-space: nowrap;
}

.muted {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.tag-out {
  color: #a8681a;
  background: #fff7e8;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 12px;
}

/* ---------------- 结果抽屉 ---------------- */
.summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.summary-item {
  padding: 12px 14px;
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  background: var(--sd-panel);
}

.summary-label {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.summary-value {
  margin-top: 4px;
  font-size: 20px;
  font-weight: 600;
}

.summary-sub {
  margin-top: 2px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.result-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 10px 0 12px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.judge-acts {
  display: flex;
  gap: 2px;
}

.detail {
  padding: 8px 16px 12px 48px;
}

.detail-block {
  margin-bottom: 12px;
}

.detail-label {
  margin-bottom: 4px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.detail-md {
  font-size: 13px;
  line-height: 1.8;
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
  padding: 10px 12px;
}

.detail-md :deep(p) {
  margin: 0 0 6px;
}

.detail-md :deep(:last-child) {
  margin-bottom: 0;
}

.detail-md :deep(.cite-no) {
  color: var(--sd-primary);
  font-weight: 600;
}

.detail-text {
  font-size: 12.5px;
  color: var(--sd-text-sub);
  line-height: 1.7;
}

.detail-err {
  margin-top: 6px;
  color: var(--sd-danger);
  font-size: 12px;
}

.detail-cite {
  margin-bottom: 8px;
  font-size: 12.5px;
}

.cite-no {
  color: var(--sd-primary);
  font-weight: 600;
  margin-right: 4px;
}

.cite-label {
  margin-right: 6px;
}

.cite-excerpt {
  margin-top: 4px;
  padding: 8px 10px;
  background: var(--sd-bg);
  border-radius: 6px;
  white-space: pre-wrap;
  color: var(--sd-text-sub);
  line-height: 1.7;
  max-height: 140px;
  overflow: auto;
}

.min-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.params-bar {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--sd-border);
}

.params-label {
  color: var(--sd-text-sub);
  font-size: 13px;
  white-space: nowrap;
}

.params-tip {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.panel-title {
  font-size: 14px;
  font-weight: 600;
}

.panel-sub {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.runs-panel {
  margin-top: var(--sd-gap);
}

.num {
  font-variant-numeric: tabular-nums;
}

.compare-head {
  display: flex;
  gap: 12px;
  margin-bottom: 14px;
}

.compare-col {
  flex: 1;
  padding: 10px 12px;
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
}

.compare-name {
  font-weight: 600;
  margin-bottom: 4px;
}

.compare-meta {
  color: var(--sd-text-sub);
  font-size: 12px;
  line-height: 1.6;
}

.compare-metrics {
  display: flex;
  gap: 12px;
  margin-top: 6px;
  font-size: 12px;
  color: var(--sd-text);
}

.cell-pass {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cell-sub {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
  font-size: 12px;
}

.top1-on {
  color: var(--sd-success, #1f9d55);
  font-size: 12px;
}

.verdict {
  color: var(--sd-text);
  font-size: 13px;
}
</style>
