<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'

import { ticketApi, type TicketDetail, type TicketItem } from '@/api/ticket'
import { usePagination } from '@/composables/usePagination'
import { useUserStore } from '@/stores/user'
import { formatTime } from '@/utils/format'

const STATUS_LABEL: Record<string, string> = {
  pending: '待分派',
  assigned: '已分派',
  processing: '处理中',
  replied: '已回复',
  reviewing: '待复核',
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
  effectiveness: '有效性回填',
  batch_merge: '并入批次',
  close: '关闭',
}

const userStore = useUserStore()
const isSecondLine = computed(() => userStore.profile?.role_code === 'secondline')
// 二线各管一类：列表固定按负责类别过滤（服务端也会强制，这里让界面与权限一致）
const ownGroup = computed(() => userStore.profile?.expert_group ?? undefined)

// 默认看「待二线处理」：分派后立刻有数据，不再让人对着空的待复核列表怀疑人生。
const filters = reactive({ status: 'assigned' as string, keyword: '' })

const { page, pageSize, total, rows, loading, load, reset } = usePagination<TicketItem>((p, size) =>
  ticketApi.list({
    page: p,
    page_size: size,
    status: filters.status || undefined,
    keyword: filters.keyword || undefined,
    // 二线只看自己负责类别的单（服务端强制锁组）；待处理队列再叠加归属人过滤。
    group_code: isSecondLine.value ? ownGroup.value : undefined,
    assignee_id: isSecondLine.value && filters.status === 'assigned' ? userStore.profile?.id : undefined,
  }),
)

onMounted(load)

// ---------------- 回填 ----------------
const dialogVisible = ref(false)
const detail = ref<TicketDetail | null>(null)
const detailLoading = ref(false)
const submitting = ref(false)
const current = ref<TicketItem | null>(null)

const form = reactive({
  effective: true,
  reason: '',
  note: '',
  faqCandidate: false,
})

const lastReply = ref<string | null>(null)

async function open(row: TicketItem): Promise<void> {
  current.value = row
  detail.value = null
  lastReply.value = null
  form.effective = true
  form.reason = ''
  form.note = ''
  form.faqCandidate = false
  dialogVisible.value = true
  detailLoading.value = true
  try {
    detail.value = await ticketApi.detail(row.id)
    const replies = detail.value.events.filter((e) => e.action === 'reply')
    lastReply.value = replies.length ? (replies[replies.length - 1].summary ?? null) : null
  } finally {
    detailLoading.value = false
  }
}

async function submit(): Promise<void> {
  if (!current.value) return
  if (!form.effective && !form.reason.trim()) {
    ElMessage.warning('判定无效时必须填写原因')
    return
  }
  submitting.value = true
  try {
    await ticketApi.effectiveness(current.value.id, {
      effective: form.effective,
      reason: form.effective ? undefined : form.reason,
      note: form.note || undefined,
      faq_candidate: form.faqCandidate,
    })
    ElMessage.success(form.effective ? '已回填有效并关闭' : '已标记无效并关闭')
    dialogVisible.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

// ---------------- 待二线处理：回复 / 提交复核 ----------------
const handleVisible = ref(false)
const handleSubmitting = ref(false)
const handleRow = ref<TicketItem | null>(null)
const replyContent = ref('')

function openHandle(row: TicketItem): void {
  handleRow.value = row
  replyContent.value = ''
  handleVisible.value = true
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
    ElMessage.success('已回复，接着点「提交复核」送待复核队列')
    handleVisible.value = false
    await load()
  } finally {
    handleSubmitting.value = false
  }
}

async function doSubmitReview(row: TicketItem): Promise<void> {
  await ticketApi.submitReview(row.id)
  ElMessage.success(`已提交复核：${row.ticket_no} 现在可在「待复核」看到`)
  await load()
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
const redirectForm = reactive({ reason: '', suggest_group_code: '', suggest_assignee_id: undefined as number | undefined })
const suggestAssignees = ref<{ id: number; name: string }[]>([])

function openRedirect(row: TicketItem): void {
  redirectRow.value = row
  redirectForm.reason = ''
  // 默认建议换组：选一个不同于当前组的；本组错人则不换组
  redirectForm.suggest_group_code = row.group_code === 'desk' ? 'network' : 'desk'
  redirectForm.suggest_assignee_id = undefined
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
  redirectSubmitting.value = true
  try {
    await ticketApi.redirect(redirectRow.value.id, {
      reason: redirectForm.reason.trim(),
      suggest_group_code: redirectForm.suggest_group_code || undefined,
      suggest_assignee_id: redirectForm.suggest_assignee_id,
    })
    ElMessage.success('已退回待分派池，一线会在队列看到红标并重新处理')
    redirectVisible.value = false
    await load()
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
        <el-radio-group v-model="filters.status" @change="reset">
          <el-radio-button value="assigned">待二线处理</el-radio-button>
          <el-radio-button value="replied">已回复待提交</el-radio-button>
          <el-radio-button value="reviewing">待复核</el-radio-button>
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
        <el-button type="primary" @click="reset">查询</el-button>
      </div>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="流程：分派后先进入「待二线处理」→ 处理人填写回复 → 点「提交复核」才会进入「待复核」→ 二线做有效性回填。系统不自动判定有效，无效必须写明原因。"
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
        <el-table-column prop="title" label="标题" min-width="220" show-overflow-tooltip />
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
        <el-table-column label="创建 / 提交时间" width="150">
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
              v-if="row.status === 'assigned' && row.is_permission === 0"
              link
              type="danger"
              @click="openRedirect(row)"
            >
              错分退回
            </el-button>
            <el-button v-if="row.status === 'replied'" link type="warning" @click="doSubmitReview(row)">
              提交复核
            </el-button>
            <el-button
              v-if="row.status === 'reviewing' || row.status === 'replied'"
              link
              type="primary"
              @click="open(row)"
            >
              有效性回填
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

    <el-dialog v-model="dialogVisible" title="二线有效性回填" width="560px" destroy-on-close>
      <el-skeleton v-if="detailLoading" :rows="4" animated />
      <template v-else-if="detail">
        <el-descriptions :column="2" border size="small" class="desc">
          <el-descriptions-item label="工单号">{{ detail.ticket_no }}</el-descriptions-item>
          <el-descriptions-item label="专业组">{{ detail.group_name }}</el-descriptions-item>
          <el-descriptions-item label="标题" :span="2">{{ detail.title }}</el-descriptions-item>
          <el-descriptions-item label="描述" :span="2">{{ detail.description || '—' }}</el-descriptions-item>
          <el-descriptions-item label="处理人">{{ detail.assignee_name ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="提单人">{{ detail.reporter_name ?? '—' }}</el-descriptions-item>
        </el-descriptions>

        <div class="reply-block">
          <div class="reply-title">一线回复（按历史方案）</div>
          <div class="reply-body">{{ lastReply || '（无回复记录）' }}</div>
        </div>

        <el-form label-width="90px">
          <el-form-item label="处理结果">
            <el-radio-group v-model="form.effective">
              <el-radio :value="true">有效，问题已解决</el-radio>
              <el-radio :value="false">无效，需重新处理</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="!form.effective" label="无效原因" required>
            <el-select v-model="form.reason" placeholder="选择/填写原因" filterable allow-create style="width: 100%">
              <el-option label="方案与现象不符" value="方案与现象不符" />
              <el-option label="知识库缺文档" value="知识库缺文档" />
              <el-option label="分组标错" value="分组标错" />
              <el-option label="权限类误判" value="权限类误判" />
              <el-option label="用户操作问题" value="用户操作问题" />
            </el-select>
          </el-form-item>
          <el-form-item label="复核备注">
            <el-input v-model="form.note" type="textarea" :rows="2" maxlength="500" placeholder="选填" />
          </el-form-item>
          <el-form-item label="FAQ 沉淀">
            <el-checkbox v-model="form.faqCandidate" :disabled="!form.effective">
              建议沉淀为 FAQ 候选（有效时才可勾选）
            </el-checkbox>
          </el-form-item>
        </el-form>
      </template>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">提交并关闭工单</el-button>
      </template>
    </el-dialog>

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
        title="写明实际处理方案或按历史方案回复。提交后到「已回复待提交」点「提交复核」，才会进入有效性回填。"
        class="tip"
      />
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

    <!-- 错分退回 -->
    <el-dialog v-model="redirectVisible" title="错分退回" width="560px" destroy-on-close>
      <div v-if="redirectRow" class="handle-head">
        <div class="muted">{{ redirectRow.ticket_no }} · {{ redirectRow.group_name }}</div>
        <div class="handle-title">{{ redirectRow.title }}</div>
      </div>
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="确认这张单派错了？退回后回到一线「待分派」队列并打红标，由一线重新分派。权限类工单不可退回。"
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
      </el-form>
      <template #footer>
        <el-button @click="redirectVisible = false">取消</el-button>
        <el-button type="danger" :loading="redirectSubmitting" @click="doRedirect">确认退回</el-button>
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
            <b>{{ ACTION_LABEL[e.action] ?? e.action }}</b>
            <div v-if="e.payload?.operator_name || e.payload?.assignee_name" class="event-payload-row">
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
</style>
