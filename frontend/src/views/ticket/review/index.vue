<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import { ticketApi, type HistoryItem, type ReplySuggestion, type TicketDetail, type TicketItem } from '@/api/ticket'
import TicketReworkTag from '@/components/TicketReworkTag.vue'
import { usePagination } from '@/composables/usePagination'
import { useTicketSync } from '@/composables/useTicketSync'
import { useUserStore } from '@/stores/user'
import { formatTime } from '@/utils/format'

const STATUS_LABEL: Record<string, string> = {
  pending: '待分派',
  assigned: '已分派',
  processing: '处理中',
  replied: '已回复',
  reviewing: '待复核',
  pending_confirm: '待报单人确认',
  closed: '已关闭',
}

const ACTION_LABEL: Record<string, string> = {
  create: '提单',
  recommend: '分派建议',
  adopt: '采纳',
  reassign: '改派',
  start: '开始处理',
  reply: '回复',
  submit_review: '提交复核',
  redirect: '错分退回',
  fix_permission: '修正权限类标记',
  confirm: '报单人验收',
  effectiveness: '有效性回填（旧）',
  batch_merge: '并入批次',
  close: '关闭',
}

// 同一个 action=redirect 承载两种语义：普通单退回一线 vs 权限类转派账号组，
// 只看 action 会把转派也显示成「错分退回」，误导看时间线的人
function eventLabel(e: { action: string; payload?: Record<string, any> | null }): string {
  if (e.action === 'redirect' && e.payload?.mode === 'transfer') return '错分转派'
  return ACTION_LABEL[e.action] ?? e.action
}

const userStore = useUserStore()
const isSecondLine = computed(() => userStore.profile?.role_code === 'secondline')
// 二线各管一类：列表固定按负责类别过滤（服务端也会强制，这里让界面与权限一致）
const ownGroup = computed(() => userStore.profile?.expert_group ?? undefined)

// 默认看「待二线处理」：分派后立刻有数据。
// 但 F5 / 重进页面要停在上次看的队列，不能悄悄跳回默认——按账号存，避免串味。
const TAB_KEY = 'smartdesk:review-tab'
const tabStorageKey = () => `${TAB_KEY}:${userStore.profile?.id ?? 'anon'}`
const VALID_TABS = ['assigned', 'pending_confirm', 'closed', '']
function restoreTab(): string {
  if (typeof window === 'undefined') return 'assigned'
  const saved = window.localStorage.getItem(tabStorageKey())
  return saved !== null && VALID_TABS.includes(saved) ? saved : 'assigned'
}

const filters = reactive({
  status: restoreTab(),
  keyword: '',
  date_from: '' as string,
  date_to: '' as string,
})

// 两个独立日期框：按 YYYY-MM-DD 字符串比较，禁止选出「起晚于止」的反向区间
function fmtDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
const disableStartAfterEnd = (d: Date) => !!filters.date_to && fmtDay(d) > filters.date_to
const disableEndBeforeStart = (d: Date) => !!filters.date_from && fmtDay(d) < filters.date_from

const { page, pageSize, total, rows, loading, load, reset } = usePagination<TicketItem>((p, size) =>
  ticketApi.list({
    page: p,
    page_size: size,
    status: filters.status || undefined,
    keyword: filters.keyword || undefined,
    // 二线只看自己负责类别的单（服务端强制锁组）；待处理队列再叠加归属人过滤。
    group_code: isSecondLine.value ? ownGroup.value : undefined,
    assignee_id: isSecondLine.value && filters.status === 'assigned' ? userStore.profile?.id : undefined,
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
  }),
)

// 一线采纳/改派后，二线待处理队列自动刷新
useTicketSync(load)

onMounted(load)

// 队列一切换就重新取数（不依赖 radio 的 change 回调），这样回复后切到
// 切到「待报单人确认」能看到刚回复的单；同时记住当前标签，刷新不再跳回默认。
// 注意：这里只刷新数据，不自动跳队列——用户想看哪个队列就停在哪个队列。
watch(
  () => filters.status,
  (status) => {
    if (typeof window !== 'undefined') window.localStorage.setItem(tabStorageKey(), status)
    void reset()
  },
)

// ---------------- 待二线处理：回复 / 提交复核 ----------------
const handleVisible = ref(false)
const handleSubmitting = ref(false)
const handleRow = ref<TicketItem | null>(null)
const replyContent = ref('')
const historyReplies = ref<HistoryItem[]>([])
const historyLoading = ref(false)
const suggestLoading = ref(false)
const suggestion = ref<ReplySuggestion | null>(null)

function openHandle(row: TicketItem): void {
  handleRow.value = row
  replyContent.value = ''
  historyReplies.value = []
  suggestion.value = null
  historyLoading.value = true
  handleVisible.value = true
  // 同类已闭环工单的历史回复，只读参考：失败就空着，不阻断手写回复。
  void ticketApi
    .historyReplies(row.id)
    .then((list) => {
      historyReplies.value = list
    })
    .catch(() => {
      historyReplies.value = []
    })
    .finally(() => {
      historyLoading.value = false
    })
}

function adoptHistoryReply(item: HistoryItem): void {
  if (item.reply_excerpt) replyContent.value = item.reply_excerpt
}

async function generateSuggestion(): Promise<void> {
  if (!handleRow.value || suggestLoading.value) return
  suggestLoading.value = true
  suggestion.value = null
  try {
    const result = await ticketApi.suggestReply(handleRow.value.id)
    suggestion.value = result
    // 资料不足时 draft 是固定提示话术，不往回复框里塞；只提示人工手写/参考历史。
    if (result.draft && !result.insufficient) {
      replyContent.value = result.draft
      ElMessage.success('已生成建议草稿，请核对后再提交')
    } else {
      ElMessage.warning('资料不足，未生成草稿，请手写或参考下方历史回复')
    }
  } catch {
    ElMessage.warning('AI 生成失败，请手写回复或参考历史方案')
  } finally {
    suggestLoading.value = false
  }
}

async function doReply(): Promise<void> {
  if (!handleRow.value) return
  if (!replyContent.value.trim()) {
    ElMessage.warning('请填写处理 / 回复内容')
    return
  }
  handleSubmitting.value = true
  try {
    await ticketApi.reply(handleRow.value.id, replyContent.value.trim())
    ElMessage.success('已回复，工单进入待报单人确认')
    handleVisible.value = false
    await reset()
  } finally {
    handleSubmitting.value = false
  }
}


// ---------------- 错分退回 ----------------
const GROUPS = [
  { code: 'desk', name: '桌面终端' },
  { code: 'network', name: '网络通信' },
  { code: 'app', name: '应用系统' },
  { code: 'account', name: '账号权限' },
  { code: 'hardware', name: '硬件设备' },
]

const redirectVisible = ref(false)
const redirectSubmitting = ref(false)
const redirectRow = ref<TicketItem | null>(null)
const redirectForm = reactive({
  reason: '',
  suggest_group_code: '',
  suggest_assignee_id: undefined as number | undefined,
  transferee_id: undefined as number | undefined,
})
const suggestAssignees = ref<{ id: number; name: string }[]>([])
// 权限类不能退回一线（账号问题必须二线处理），同一个入口改成"转派账号组"：
// 状态保持已分派、直接换处理人，一线队列里不会出现这张单的红标
const isTransferMode = computed(() => redirectRow.value?.is_permission === 1)

function openRedirect(row: TicketItem): void {
  redirectRow.value = row
  redirectForm.reason = ''
  redirectForm.suggest_assignee_id = undefined
  redirectForm.transferee_id = undefined
  // 权限类固定转给账号权限组；普通单默认建议换一个组，本组错人则不换组
  redirectForm.suggest_group_code =
    row.is_permission === 1 ? 'account' : row.group_code === 'desk' ? 'network' : 'desk'
  void loadSuggestAssignees()
  redirectVisible.value = true
}

async function loadSuggestAssignees(): Promise<void> {
  const code = redirectForm.suggest_group_code
  if (!code) {
    suggestAssignees.value = []
    return
  }
  try {
    const list = await ticketApi.assignees('secondline', code)
    suggestAssignees.value = list.map((a) => ({ id: a.id, name: a.name }))
  } catch {
    suggestAssignees.value = []
  }
}

async function doRedirect(): Promise<void> {
  if (!redirectRow.value) return
  if (!redirectForm.reason.trim()) {
    ElMessage.warning('请填写错分原因（用于 badcase 分类）')
    return
  }
  if (isTransferMode.value && !redirectForm.transferee_id) {
    ElMessage.warning('权限类工单不能退回一线，请选择账号权限组的接收人')
    return
  }
  redirectSubmitting.value = true
  try {
    await ticketApi.redirect(redirectRow.value.id, {
      reason: redirectForm.reason.trim(),
      ...(isTransferMode.value
        ? { transferee_id: redirectForm.transferee_id }
        : {
            suggest_group_code: redirectForm.suggest_group_code || undefined,
            suggest_assignee_id: redirectForm.suggest_assignee_id,
          }),
    })
    ElMessage.success(
      isTransferMode.value
        ? '已转派给账号权限组二线，工单仍是已分派，不会退回一线'
        : '已退回待分派池，一线会在队列看到红标并重新处理'
    )
    redirectVisible.value = false
    await reset()
  } finally {
    redirectSubmitting.value = false
  }
}

// ---------------- 详情 ----------------
const detailVisible = ref(false)
const eventDetail = ref<TicketDetail | null>(null)
const detailDrawerLoading = ref(false)

async function openDetail(row: TicketItem): Promise<void> {
  detailVisible.value = true
  eventDetail.value = null
  detailDrawerLoading.value = true
  try {
    eventDetail.value = await ticketApi.detail(row.id)
  } finally {
    detailDrawerLoading.value = false
  }
}
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="sd-card">
      <div class="sd-toolbar queue-bar">
        <el-radio-group v-model="filters.status">
          <el-radio-button value="assigned">待二线处理</el-radio-button>
          <el-radio-button value="pending_confirm">待报单人确认</el-radio-button>
          <el-radio-button value="closed">已闭环</el-radio-button>
          <el-radio-button value="">全部</el-radio-button>
        </el-radio-group>
        <el-input
          v-model="filters.keyword"
          placeholder="标题 / 工单号"
          clearable
          style="width: 200px"
          @keyup.enter="reset"
        />
        <el-date-picker
          v-model="filters.date_from"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="提单起日"
          :disabled-date="disableStartAfterEnd"
          style="width: 150px"
        />
        <span style="color: #909399">至</span>
        <el-date-picker
          v-model="filters.date_to"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="提单止日"
          :disabled-date="disableEndBeforeStart"
          style="width: 150px"
        />
        <el-button type="primary" @click="reset">查询</el-button>
      </div>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="流程：分派后进入「待二线处理」→ 处理人填写回复 → 自动进入「待报单人确认」→ 由报单人验收：有效则关单，无效则带反馈退回本人重做。判定权在报单人，二线不自判。列表「提单时间」是员工报修时间，各节点时间请点「详情」看事件流。"
        class="tip"
      />
      <el-alert
        v-if="isSecondLine"
        type="warning"
        :closable="false"
        show-icon
        :title="`当前账号只负责「${userStore.profile?.expert_group_name ?? '本类别'}」专业组，其他专家的工单不可见、不可处理。`"
        class="tip"
      />

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="ticket_no" label="工单号" width="160" />
        <el-table-column prop="title" label="标题" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">
            <TicketReworkTag :flag="row.is_returned" :status="row.status" />
            <span>{{ row.title }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="group_name" label="专业组" width="110" />
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.is_permission === 1" type="danger" size="small" effect="plain">权限类</el-tag>
            <span v-else class="muted">普通</span>
          </template>
        </el-table-column>
        <el-table-column prop="assignee_name" label="处理人" width="100">
          <template #default="{ row }">{{ row.assignee_name ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag
              :type="
                row.status === 'reviewing'
                  ? 'warning'
                  : row.status === 'replied'
                    ? 'success'
                    : row.status === 'closed'
                      ? 'info'
                      : 'primary'
              "
              size="small"
            >
              {{ STATUS_LABEL[row.status] ?? row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="提单时间" width="120">
          <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="300" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'assigned' || row.status === 'processing'"
              link
              type="success"
              @click="openHandle(row)"
            >
              回复
            </el-button>
            <el-button
              v-if="row.status === 'assigned'"
              link
              :type="row.is_permission === 1 ? 'warning' : 'danger'"
              @click="openRedirect(row)"
            >
              {{ row.is_permission === 1 ? '转派账号组' : '错分退回' }}
            </el-button>
            <el-button link @click="openDetail(row)">详情</el-button>
            <span v-if="row.status === 'closed'" class="muted">已闭环</span>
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
          @current-change="load"
          @size-change="reset"
        />
      </div>
    </el-card>

    <!-- 待二线处理：填写回复 -->
    <el-dialog v-model="handleVisible" title="填写处理 / 回复方案" width="560px" destroy-on-close>
      <div v-if="handleRow" class="handle-head">
        <div class="muted">{{ handleRow.ticket_no }}</div>
        <div class="handle-title">{{ handleRow.title }}</div>
      </div>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="写明实际处理方案或按历史方案回复。提交后工单直接进入「待报单人确认」，由报单人验收，无需再点提交复核。"
        class="tip"
      />
      <div class="ai-suggest-bar">
        <el-button type="primary" plain :loading="suggestLoading" @click="generateSuggestion">
          AI 生成建议回复
        </el-button>
        <span class="muted">基于知识库 + FAQ 检索生成草稿，需人工核对后提交</span>
      </div>
      <div v-if="suggestion" class="ai-suggest-result">
        <el-alert
          v-if="suggestion.insufficient"
          type="warning"
          :closable="false"
          show-icon
          :title="suggestion.note || '现有资料未覆盖该问题，建议手写回复'"
          class="tip"
        />
        <el-alert
          v-else-if="suggestion.note"
          type="info"
          :closable="false"
          show-icon
          :title="suggestion.note"
          class="tip"
        />
        <div v-if="suggestion.citations.length" class="block-title">引用来源</div>
        <div v-for="c in suggestion.citations" :key="c.no" class="history-item">
          <div class="history-head">
            <span class="history-no">[{{ c.no }}]</span>
            <span class="history-title">{{ c.doc_name }}</span>
            <span class="muted">相似度 {{ c.score }}</span>
          </div>
          <div class="history-reply">{{ c.excerpt }}</div>
        </div>
        <div v-if="suggestion.trace_url" class="muted trace-link">
          <a :href="suggestion.trace_url" target="_blank" rel="noopener">查看 LangSmith trace</a>
        </div>
      </div>
      <div class="history-ref">
        <div class="block-title">
          同类历史回复参考 <span class="muted">（点「采用」填入，可再修改）</span>
        </div>
        <div v-if="historyLoading" class="muted">加载中…</div>
        <div v-else-if="historyReplies.length === 0" class="muted">暂无同类已闭环工单的回复参考</div>
        <div v-for="h in historyReplies" :key="h.id" class="history-item">
          <div class="history-item-head">
            <span>{{ h.ticket_no }} · {{ h.title }}</span>
            <el-button link type="primary" :disabled="!h.reply_excerpt" @click="adoptHistoryReply(h)">
              采用
            </el-button>
          </div>
          <div class="history-item-body">{{ h.reply_excerpt || '（无回复摘要）' }}</div>
        </div>
      </div>
      <el-input
        v-model="replyContent"
        type="textarea"
        :rows="6"
        maxlength="2000"
        show-word-limit
        placeholder="例：先确认本机可访问 vpn.company.com:443；若提示证书错误，按系统时间校准后重试。"
      />
      <template #footer>
        <el-button @click="handleVisible = false">取消</el-button>
        <el-button type="primary" :loading="handleSubmitting" @click="doReply">提交回复</el-button>
      </template>
    </el-dialog>

    <!-- 错分退回（普通单）/ 转派账号组（权限类单） -->
    <el-dialog
      v-model="redirectVisible"
      :title="isTransferMode ? '转派账号权限组' : '错分退回'"
      width="560px"
      destroy-on-close
    >
      <div v-if="redirectRow" class="handle-head">
        <div class="muted">{{ redirectRow.ticket_no }} · {{ redirectRow.group_name }}</div>
        <div class="handle-title">{{ redirectRow.title }}</div>
      </div>
      <el-alert
        v-if="isTransferMode"
        type="warning"
        :closable="false"
        show-icon
        title="权限类工单必须二线处理，不能退回一线。选账号权限组的接收人直接转派，工单保持「已分派」。"
        class="tip"
      />
      <el-alert
        v-else
        type="warning"
        :closable="false"
        show-icon
        title="确认这张单派错了？退回后回到一线「待分派」队列并打红标，由一线重新分派。"
        class="tip"
      />
      <el-form label-width="110px">
        <el-form-item label="错分原因" required>
          <el-input
            v-model="redirectForm.reason"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
            placeholder="例：这是打印机驱动问题，应归桌面组，误派到网络组"
          />
        </el-form-item>
        <el-form-item v-if="isTransferMode" label="转派给" required>
          <el-select
            v-model="redirectForm.transferee_id"
            placeholder="选择账号权限组二线"
            style="width: 100%"
          >
            <el-option v-for="a in suggestAssignees" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
          <div v-if="!suggestAssignees.length" class="form-tip">
            账号权限组暂无可用的二线工程师，请先在用户管理里配置
          </div>
        </el-form-item>
        <template v-else>
          <el-form-item label="建议专业组">
            <el-select
              v-model="redirectForm.suggest_group_code"
              placeholder="请选择"
              style="width: 100%"
              @change="loadSuggestAssignees"
            >
              <el-option v-for="g in GROUPS" :key="g.code" :label="g.name" :value="g.code" />
            </el-select>
          </el-form-item>
          <el-form-item label="建议处理人">
            <el-select
              v-model="redirectForm.suggest_assignee_id"
              placeholder="可留空，由一线决定"
              clearable
              style="width: 100%"
            >
              <el-option v-for="a in suggestAssignees" :key="a.id" :label="a.name" :value="a.id" />
            </el-select>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="redirectVisible = false">取消</el-button>
        <el-button
          :type="isTransferMode ? 'primary' : 'danger'"
          :loading="redirectSubmitting"
          @click="doRedirect"
        >
          {{ isTransferMode ? '确认转派' : '确认退回' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 事件流详情 -->
    <el-drawer v-model="detailVisible" title="工单事件流" size="520px">
      <el-skeleton v-if="detailDrawerLoading" :rows="6" animated />
      <template v-else-if="eventDetail">
        <el-descriptions :column="1" border size="small" class="desc">
          <el-descriptions-item label="工单号">{{ eventDetail.ticket_no }}</el-descriptions-item>
          <el-descriptions-item label="标题">{{ eventDetail.title }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ STATUS_LABEL[eventDetail.status] ?? eventDetail.status }}
          </el-descriptions-item>
          <el-descriptions-item label="处理人">{{ eventDetail.assignee_name ?? '—' }}</el-descriptions-item>
        </el-descriptions>
        <div class="block-title">事件流（append-only）</div>
        <el-timeline>
          <el-timeline-item
            v-for="e in eventDetail.events"
            :key="e.id"
            :timestamp="formatTime(e.create_at)"
            placement="top"
          >
            <b>{{ eventLabel(e) }}</b>
            <div v-if="e.action === 'confirm' && e.payload?.reporter_name" class="event-payload-row">
              <span>报单人：{{ e.payload.reporter_name }}</span>
              <span>验收人：{{ e.payload.verifier_name ?? e.operator_name }}</span>
              <span v-if="e.payload.verified_by_admin" class="admin-tag">管理员代验</span>
            </div>
            <div v-else-if="e.action === 'redirect' && e.payload?.reason" class="event-payload-row">
              <span>错分原因：{{ e.payload.reason }}</span>
              <span v-if="e.payload.suggest_group_name">建议组：{{ e.payload.suggest_group_name }}</span>
              <span v-if="e.payload.suggest_assignee_name">建议人：{{ e.payload.suggest_assignee_name }}</span>
              <span v-if="e.payload.to_assignee_name">转给：{{ e.payload.to_assignee_name }}</span>
            </div>
            <div v-else-if="e.payload?.operator_name || e.payload?.assignee_name" class="event-payload-row">
              <span v-if="e.payload.operator_name">操作人：{{ e.payload.operator_name }}</span>
              <span v-if="e.payload.assignee_name">处理人：{{ e.payload.assignee_name }}</span>
            </div>
            <span v-else class="muted"> · {{ e.operator_name ?? '系统' }}</span>
            <div v-if="e.summary" class="event-summary">{{ e.summary }}</div>
          </el-timeline-item>
        </el-timeline>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.queue-bar {
  flex-wrap: wrap;
  gap: 10px;
}

.tip {
  margin-bottom: 12px;
}

.muted {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.desc {
  margin-bottom: 14px;
}

.reply-block {
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
  padding: 10px 12px;
  margin-bottom: 14px;
}

.reply-title {
  font-size: 12px;
  color: var(--sd-text-sub);
  margin-bottom: 4px;
}

.reply-by {
  color: var(--sd-primary);
}

.reply-body {
  font-size: 13px;
  line-height: 1.7;
}

.handle-head {
  margin-bottom: 12px;
}

.handle-title {
  font-size: 15px;
  font-weight: 600;
  margin-top: 4px;
}

.block-title {
  font-weight: 600;
  margin: 16px 0 8px;
}

.history-ref {
  margin-bottom: 12px;
}

.ai-suggest-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}

.ai-suggest-result {
  border: 1px dashed var(--sd-primary);
  border-radius: 6px;
  padding: 8px 10px;
  margin-bottom: 12px;
}

.trace-link {
  margin-top: 8px;
}

.trace-link a {
  color: var(--sd-primary);
}

.history-item {
  border: 1px solid var(--sd-border);
  border-radius: 6px;
  padding: 8px 10px;
  margin-bottom: 6px;
  background: var(--sd-bg);
}

.history-item-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 600;
}

.history-item-body {
  font-size: 12px;
  color: var(--sd-text-sub);
  line-height: 1.6;
  margin-top: 4px;
  white-space: pre-wrap;
}

.event-summary {
  font-size: 12px;
  color: var(--sd-text-sub);
  line-height: 1.6;
  margin-top: 2px;
}

.event-payload-row {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--sd-text-sub);
  margin-top: 2px;
}

.admin-tag {
  color: #b8860b;
  border: 1px solid #e6c27a;
  border-radius: 4px;
  padding: 0 6px;
  font-size: 11px;
}

.form-tip {
  color: var(--sd-danger);
  font-size: 12px;
  line-height: 1.6;
  margin-top: 4px;
}
</style>
