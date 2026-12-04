<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'

import {
  reportApi,
  type ReportStatus,
  type WeeklyReport,
  type WeeklyReportItem,
} from '@/api/report'

const STATUS_LABEL: Record<ReportStatus, string> = {
  generating: '生成中',
  success: '已自检',
  need_input: '自检未通过',
  fail: '生成失败',
}
const STATUS_TAG: Record<ReportStatus, 'success' | 'warning' | 'danger' | 'info'> = {
  success: 'success',
  need_input: 'warning',
  fail: 'danger',
  generating: 'info',
}

const days = ref(7)
const current = ref<WeeklyReport | null>(null)
const history = ref<WeeklyReportItem[]>([])
const loading = ref(false)
const generating = ref(false)
const switching = ref(false)

let timer: number | undefined
let waited = 0
let pollFailures = 0
let selectSeq = 0

const findings = computed(() => current.value?.findings ?? {})
const created = computed(() => findings.value.created ?? 0)
const closed = computed(() => findings.value.closed ?? 0)
const closeRate = computed(() => findings.value.close_rate ?? 0)
const duration = computed(() => findings.value.duration_hours ?? {})
const permission = computed(() => findings.value.permission ?? {})
const faq = computed(() => findings.value.faq ?? {})
const misroutedDetail = computed(() => findings.value.misrouted_detail ?? [])
const misroutedTotal = computed(() => findings.value.misrouted_total ?? 0)
const misroutedRate = computed(() => findings.value.misrouted_rate ?? 0)

const isStale = computed(
  () => !!current.value && current.value.status !== 'generating' && current.value.days !== days.value,
)

const rangeText = computed(() => {
  const item = current.value
  if (!item) return ''
  return `近 ${item.days} 天 · ${item.period_start.slice(5)} ~ ${item.period_end.slice(5)}`
})

const durationText = computed(() => {
  const avg = duration.value.avg ?? 0
  const median = duration.value.median ?? 0
  return `中位 ${median} 小时 · 最长 ${duration.value.max ?? 0} 小时`
})

function shortRange(item: WeeklyReportItem): string {
  return `${item.period_start.slice(5)} ~ ${item.period_end.slice(5)}`
}

function costText(item: WeeklyReportItem): string {
  if (item.status === 'generating') return '生成中…'
  if (item.cost_ms) return `${(item.cost_ms / 1000).toFixed(1)} 秒`
  return item.note ? item.note.slice(0, 18) : '—'
}

/** 模型写的是 Markdown 的四段；没有引入 md 依赖，这里按行做最小渲染（先转义再上样式） */
function renderContent(md: string): string {
  const esc = (s: string) =>
    s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const bold = (s: string) => s.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
  const out: string[] = []
  let list: string[] = []
  const flush = () => {
    if (list.length) {
      out.push(`<ul>${list.map((i) => `<li>${i}</li>`).join('')}</ul>`)
      list = []
    }
  }
  for (const raw of md.split(/\r?\n/)) {
    const line = esc(raw.trim())
    if (!line) continue
    const head = line.match(/^\*\*(.+)\*\*$/) ?? line.match(/^#{1,4}\s*(.+)$/)
    if (head) {
      flush()
      out.push(`<h4>${head[1]}</h4>`)
      continue
    }
    const bullet = line.match(/^[-•]\s+(.*)$/) ?? line.match(/^\d+[.、]\s+(.*)$/)
    if (bullet) {
      list.push(bold(bullet[1]))
      continue
    }
    flush()
    out.push(`<p>${bold(line)}</p>`)
  }
  flush()
  return out.join('')
}

function stopPolling(): void {
  if (timer !== undefined) {
    window.clearInterval(timer)
    timer = undefined
  }
}

async function loadHistory(): Promise<void> {
  const res = await reportApi.list({ page: 1, page_size: 12 })
  history.value = res.items
}

async function selectReport(id: number): Promise<void> {
  if (generating.value || current.value?.id === id) return
  // 只淡出正文区、不动整页骨架：详情接口很快，切骨架会让刚点的历史列表一起闪掉。
  const seq = ++selectSeq
  switching.value = true
  try {
    const detail = await reportApi.detail(id)
    if (seq !== selectSeq) return // 期间又点了别的期次，丢弃这次旧结果
    current.value = detail
    // 同步窗口下拉框与所选报告的口径：否则会弹"展示与所选不一致"告警把页面顶一下。
    days.value = detail.days
  } finally {
    if (seq === selectSeq) switching.value = false
  }
}

function startPolling(id: number): void {
  stopPolling()
  waited = 0
  pollFailures = 0
  timer = window.setInterval(async () => {
    waited += 3000
    try {
      const detail = await reportApi.detail(id, true)
      pollFailures = 0
      current.value = detail
      if (detail.status !== 'generating') {
        stopPolling()
        generating.value = false
        await loadHistory()
        if (detail.status === 'success') ElMessage.success('周报已生成')
        else if (detail.status === 'need_input') ElMessage.warning('周报已生成，但自检未通过，请复核')
        else ElMessage.error(detail.note ?? '生成失败，请稍后重试')
      } else if (waited > 180000) {
        stopPolling()
        generating.value = false
        ElMessage.warning('生成时间较长，已停止等待。稍后可在历史期次里刷新查看')
      }
    } catch {
      // 单次超时/网络抖动不终止轮询：周报在后台照常跑，只是这一下没读到状态。
      // 连续失败 5 次（约 15 秒）才放弃，避免偶发抖动把页面永久卡在骨架屏。
      pollFailures += 1
      if (pollFailures >= 5) {
        stopPolling()
        generating.value = false
        ElMessage.warning('暂时读不到生成进度，后台可能仍在生成，请稍后在历史期次里刷新查看')
      }
    }
  }, 3000)
}

async function generate(): Promise<void> {
  if (generating.value) return
  generating.value = true
  try {
    const createdReport = await reportApi.generate(days.value)
    current.value = createdReport
    startPolling(createdReport.id)
  } catch {
    generating.value = false
  }
}

async function copyReport(): Promise<void> {
  if (!current.value?.content) return
  await navigator.clipboard.writeText(current.value.content)
  ElMessage.success('已复制正文')
}

function downloadReport(): void {
  const report = current.value
  if (!report?.content) return
  const blob = new Blob([report.content], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `运营周报-${report.period_start}-${report.period_end}.md`
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(async () => {
  loading.value = true
  try {
    await loadHistory()
    const latest = history.value.find((i) => i.status !== 'generating' && i.status !== 'fail')
    if (latest) current.value = await reportApi.detail(latest.id)
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="sd-page">
    <div class="head">
      <div>
        <h2 class="title">运营周报</h2>
        <p class="sub">
          <template v-if="current">
            <span>{{ rangeText }}</span>
            <span class="sep">|</span>
            <span>生成于 {{ current.create_at.slice(5, 16) }}</span>
            <template v-if="current.model">
              <span class="sep">|</span>
              <span>{{ current.model }} · {{ costText(current) }}</span>
            </template>
            <span class="sep">|</span>
            <span>{{ current.generated_by_name }}</span>
          </template>
          <template v-else>按固定五节点生成，数字全部来自工单台账与 FAQ 库</template>
        </p>
      </div>
      <div class="actions">
        <el-select v-model="days" style="width: 108px" :disabled="generating">
          <el-option :value="7" label="近 7 天" />
          <el-option :value="30" label="近 30 天" />
        </el-select>
        <el-button type="primary" :loading="generating" @click="generate">生成周报</el-button>
        <el-button :disabled="!current?.content" @click="copyReport">复制</el-button>
        <el-button :disabled="!current?.content" @click="downloadReport">下载 .md</el-button>
      </div>
    </div>

    <el-alert
      v-if="isStale"
      type="warning"
      :closable="false"
      show-icon
      class="stale"
      :title="`当前展示的是近 ${current?.days} 天的报告，与所选「近 ${days} 天」不一致，点「生成周报」按新窗口重新生成。`"
    />
    <el-alert
      v-if="current?.status === 'need_input'"
      type="warning"
      :closable="false"
      show-icon
      class="stale"
      :title="`自检未通过：${current.note ?? '报告里的数字可能有对不上的地方，建议复核后再使用'}`"
    />
    <el-alert
      v-if="current?.status === 'fail'"
      type="error"
      :closable="false"
      show-icon
      class="stale"
      :title="`${current.note ?? '生成失败，请稍后重试'}（可再次点击「生成周报」）`"
    />

    <el-skeleton v-if="loading" :rows="10" animated class="skeleton" />

    <template v-else-if="current">
      <el-skeleton v-if="current.status === 'generating'" :rows="8" animated class="skeleton">
        <template #template>
          <div class="gen-tip">正在生成，约 20~40 秒：取数 → 归因统计 → 汇总 → 撰写 → 自检</div>
          <el-skeleton-item variant="p" style="width: 60%" />
          <el-skeleton-item variant="text" />
          <el-skeleton-item variant="text" />
          <el-skeleton-item variant="p" style="width: 45%" />
          <el-skeleton-item variant="text" />
          <el-skeleton-item variant="text" />
        </template>
      </el-skeleton>

      <template v-else>
        <div class="report-content" :class="{ 'is-switching': switching }">
        <el-row :gutter="12" class="metrics">
          <el-col :span="6">
            <div class="metric">
              <div class="label">新增工单</div>
              <div class="value">{{ created }}<small>张</small></div>
              <div class="foot">窗口内创建</div>
            </div>
          </el-col>
          <el-col :span="6">
            <div class="metric">
              <div class="label">闭环工单</div>
              <div class="value">{{ closed }}<small>张</small></div>
              <div class="foot">窗口内关闭</div>
            </div>
          </el-col>
          <el-col :span="6">
            <div class="metric">
              <div class="label">闭环率</div>
              <div class="value">{{ closeRate }}<small>%</small></div>
              <div class="foot">闭环 ÷ 新增</div>
            </div>
          </el-col>
          <el-col :span="6">
            <div class="metric">
              <div class="label">平均处理时长</div>
              <div class="value">{{ duration.avg ?? 0 }}<small>小时</small></div>
              <div class="foot">{{ durationText }}</div>
            </div>
          </el-col>
        </el-row>

        <el-row class="strip">
          <el-col :span="6" class="strip-cell">
            <div class="k">待验收存量<span class="caliber">截至今日</span></div>
            <div class="v">{{ findings.pending_confirm ?? 0 }}<em>张</em></div>
          </el-col>
          <el-col :span="6" class="strip-cell">
            <div class="k">权限类占比<span class="caliber">窗口内</span></div>
            <div class="v">{{ permission.count ?? 0 }}<em>张 · {{ permission.rate ?? 0 }}%</em></div>
          </el-col>
          <el-col :span="6" class="strip-cell">
            <div class="k">疑似错分线索<span class="caliber">规则判定</span></div>
            <div class="v">{{ misroutedTotal }}<em>张 · {{ misroutedRate }}%</em></div>
          </el-col>
          <el-col :span="6" class="strip-cell">
            <div class="k">FAQ 回流<span class="caliber">窗口内</span></div>
            <div class="v">{{ faq.proposed ?? 0 }}<em>条候选 · {{ faq.effective ?? 0 }} 个版本生效</em></div>
          </el-col>
        </el-row>

        <el-row :gutter="16" class="grid">
          <el-col :span="17">
            <el-card shadow="never" class="report">
              <template #header>
                <div class="card-head">
                  <span class="card-title">报告正文</span>
                  <el-tag :type="STATUS_TAG[current.status]" size="small" effect="plain">
                    {{ STATUS_LABEL[current.status] }}
                  </el-tag>
                </div>
              </template>
              <div class="report-body" v-html="renderContent(current.content ?? '')" />

              <div v-if="misroutedDetail.length" class="detail">
                <div class="detail-title">疑似错分明细（规则重算首选组 ≠ 实派组）</div>
                <el-table :data="misroutedDetail" size="small" border>
                  <el-table-column prop="title" label="工单标题" min-width="220" show-overflow-tooltip />
                  <el-table-column label="推荐组 → 实派组" width="190">
                    <template #default="{ row }">
                      <span>{{ row.from_group }}</span>
                      <span class="arrow">→</span>
                      <span>{{ row.to_group }}</span>
                    </template>
                  </el-table-column>
                  <el-table-column label="命中词" width="130">
                    <template #default="{ row }">
                      {{ row.keywords?.join('、') || '—' }}
                    </template>
                  </el-table-column>
                  <el-table-column prop="confidence" label="置信度" width="86" />
                </el-table>
              </div>

              <div class="caliber-note">
                口径：新增按创建时间、闭环按关闭时间落在窗口内统计；疑似错分是规则按标题重算首选组与实派组不一致且置信度 ≥30
                的单，已排除尚未分派的「待定组」，<b>仅供复盘参考，不等于真实错分率</b>；待验收存量为当前时点快照。
              </div>
            </el-card>
          </el-col>

          <el-col :span="7">
            <el-card shadow="never" class="history">
              <template #header>
                <div class="card-head">
                  <span class="card-title">历史期次</span>
                  <span class="muted">共 {{ history.length }} 期</span>
                </div>
              </template>
              <div
                v-for="item in history"
                :key="item.id"
                class="hist-item"
                :class="{ active: item.id === current.id }"
                @click="selectReport(item.id)"
              >
                <div>
                  <div class="range">{{ shortRange(item) }}</div>
                  <div class="meta">近 {{ item.days }} 天 · {{ costText(item) }}</div>
                </div>
                <el-tag :type="STATUS_TAG[item.status]" size="small" effect="plain">
                  {{ STATUS_LABEL[item.status] }}
                </el-tag>
              </div>
              <div v-if="!history.length" class="muted empty">还没有历史期次</div>
            </el-card>
          </el-col>
        </el-row>
        </div>
      </template>
    </template>

    <el-empty v-else description="还没有生成过周报">
      <el-button type="primary" @click="generate">生成第一份周报</el-button>
    </el-empty>
  </div>
</template>

<style scoped>
.head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}
.title {
  margin: 0 0 4px;
  font-size: 20px;
  font-weight: 600;
}
.sub {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.sep {
  margin: 0 8px;
  color: var(--el-border-color);
}
.actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
}
.stale {
  margin-bottom: 12px;
}
.skeleton {
  padding: 18px;
  background: var(--el-bg-color);
  border-radius: 8px;
}
.gen-tip {
  margin-bottom: 14px;
  color: var(--el-color-primary);
  font-size: 13px;
}
.metrics {
  margin-bottom: 12px;
}
.metric {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 14px 16px;
  height: 100%;
}
.metric .label {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.metric .value {
  font-size: 26px;
  font-weight: 600;
  line-height: 1.3;
  margin-top: 4px;
}
.metric .value small {
  font-size: 13px;
  font-weight: 400;
  color: var(--el-text-color-placeholder);
  margin-left: 3px;
}
.metric .foot {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
  margin-top: 2px;
}
.strip {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  margin-bottom: 16px;
}
.strip-cell {
  padding: 12px 16px;
  border-right: 1px solid var(--el-border-color-lighter);
}
.strip-cell:last-child {
  border-right: 0;
}
.strip .k {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.strip .v {
  font-size: 17px;
  font-weight: 600;
  margin-top: 2px;
}
.strip .v em {
  font-style: normal;
  font-size: 12px;
  font-weight: 400;
  color: var(--el-text-color-placeholder);
  margin-left: 4px;
}
.caliber {
  font-size: 11px;
  color: var(--el-text-color-placeholder);
  background: var(--el-fill-color-light);
  border-radius: 3px;
  padding: 1px 5px;
  margin-left: 6px;
}
.grid {
  align-items: flex-start;
}
/* 切换历史期次时正文区轻微淡出淡入：无需整页骨架，原地换数据即可。
   过渡很短，避免详情秒回时出现明显闪烁。 */
.report-content {
  transition: opacity 0.18s ease;
}
.report-content.is-switching {
  opacity: 0.45;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.card-title {
  font-weight: 600;
}
.muted {
  color: var(--el-text-color-placeholder);
  font-size: 12px;
}
.report-body {
  font-size: 14px;
  line-height: 1.85;
  color: var(--el-text-color-regular);
}
.report-body :deep(h4) {
  margin: 18px 0 8px;
  padding-left: 9px;
  border-left: 3px solid var(--el-color-primary);
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  line-height: 1.4;
}
.report-body :deep(h4:first-child) {
  margin-top: 0;
}
.report-body :deep(p) {
  margin: 0 0 10px;
}
.report-body :deep(ul) {
  margin: 0 0 12px;
  padding-left: 20px;
}
.report-body :deep(li) {
  margin-bottom: 6px;
}
.detail {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px dashed var(--el-border-color);
}
.detail-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 8px;
}
.arrow {
  margin: 0 6px;
  color: var(--el-text-color-placeholder);
}
.caliber-note {
  margin-top: 16px;
  padding: 10px 12px;
  background: var(--el-fill-color-lighter);
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}
.history :deep(.el-card__body) {
  padding: 6px 8px 10px;
}
.hist-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 10px;
  border-radius: 6px;
  cursor: pointer;
}
.hist-item:hover {
  background: var(--el-fill-color-light);
}
.hist-item.active {
  background: var(--el-color-primary-light-9);
}
.hist-item.active .range {
  color: var(--el-color-primary);
  font-weight: 500;
}
.hist-item .range {
  font-size: 13px;
}
.hist-item .meta {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}
.empty {
  padding: 12px 0;
}
</style>
