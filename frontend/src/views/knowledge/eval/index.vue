<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, VideoPlay } from '@element-plus/icons-vue'

import {
  evalApi,
  type EvalCase,
  type EvalCasePayload,
  type EvalRun,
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
const filters = reactive({
  keyword: '',
  category: undefined as string | undefined,
  enabled: undefined as number | undefined,
})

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
  await Promise.all([load(), refreshStats()])
})

// ---------------- 运行 ----------------
const runName = ref('')
const running = ref(false)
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
    })
    runResult.value = res
    resultVisible.value = true
    ElMessage.success(
      `已完成 ${res.total} 条，Top-${res.top_k} 命中率 ${(res.hit_rate * 100).toFixed(0)}%`,
    )
    await Promise.all([load(), refreshStats()])
  } finally {
    running.value = false
  }
}

// ---------------- 用例编辑 ----------------
const editVisible = ref(false)
const saving = ref(false)
const editing = ref<EvalCase | null>(null)
const form = reactive<EvalCasePayload>({
  question: '',
  expected_hit: '',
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
    { label: '有依据回答比例', value: `${(r.grounded_rate * 100).toFixed(0)}%`, sub: '资料内用例带引用' },
    { label: '无依据处理率', value: `${(r.no_answer_rate * 100).toFixed(0)}%`, sub: '资料外明说没有' },
    { label: '本次口径', value: `K=${r.top_k}`, sub: `阈值 ${r.min_score} · ${r.model ?? '—'}` },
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
          耗时 {{ ((runResult.took_ms ?? 0) / 1000).toFixed(1) }}s ·
          串行执行以避免模型限流 · 命中率目标 ≥ 75%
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
</style>
