<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { systemApi } from '@/api/system'
import { ticketApi, type Assignee, type BatchItem, type HistoryItem, type ReplySuggestion, type RecommendResult, type TicketDetail, type TicketItem, type TicketStats } from '@/api/ticket'
import type { DictItem } from '@/api/types'
import TicketReworkTag from '@/components/TicketReworkTag.vue'
import { usePagination } from '@/composables/usePagination'
import { restoreView, watchPersisted } from '@/composables/usePersistedView'
import { useTicketSync } from '@/composables/useTicketSync'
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

const STATUS_TAG: Record<string, 'info' | 'primary' | 'warning' | 'success' | 'danger'> = {
  pending: 'info',
  assigned: 'primary',
  processing: 'warning',
  replied: 'success',
  reviewing: 'warning',
  closed: 'info',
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
// 操作人 = 执行分派的当前登录用户（只读展示，不含在表单里）
const operatorName = computed(() => userStore.profile?.name ?? userStore.profile?.username ?? '当前用户')

const stats = ref<TicketStats>({ pending: 0, permission_pending: 0, candidate_batches: 0, reviewing: 0 })
const groups = ref<DictItem[]>([])
const assignees = ref<Assignee[]>([])
const batches = ref<BatchItem[]>([])

const filters = reactive(
  restoreView('dispatch-filters', {
    status: 'pending' as string | undefined,
    group_code: undefined as string | undefined,
    keyword: '',
    is_permission: undefined as number | undefined,
    redirected: undefined as number | undefined,
    date_from: '' as string,
    date_to: '' as string,
  }),
)
// 筛选条件按账号记住：切走再回来 / F5 停在上次的筛选
watchPersisted('dispatch-filters', filters)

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
    status: filters.status,
    group_code: filters.group_code,
    keyword: filters.keyword || undefined,
    is_permission: filters.is_permission,
    redirected: filters.redirected,
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
  }),
)

const secondLineOnly = computed(() => assignees.value.filter((a) => a.role_code === 'secondline'))
const permissionCount = computed(() => rows.value.filter((r) => r.is_permission === 1).length)

async function refreshAll(): Promise<void> {
  const [s, b] = await Promise.all([ticketApi.stats(), ticketApi.batches('candidate')])
  stats.value = s
  batches.value = b
}

// 别的登录位分派/退回/闭环后，本页队列与统计一起自动刷新，不用手动 F5
useTicketSync(async () => {
  await Promise.all([load(), refreshAll()])
})

onMounted(async () => {
  const [dicts, people] = await Promise.all([
    systemApi.listDicts('ticket_group'),
    ticketApi.assignees(),
  ])
  groups.value = dicts
  assignees.value = people
  await Promise.all([load(), refreshAll()])
})

function resetFilters(): void {
  filters.status = 'pending'
  filters.group_code = undefined
  filters.keyword = ''
  filters.is_permission = undefined
  filters.redirected = undefined
  filters.date_from = ''
  filters.date_to = ''
  reset()
}

// ---------------- 推荐抽屉 ----------------
const drawerVisible = ref(false)
const recommendLoading = ref(false)
const recommendation = ref<RecommendResult | null>(null)
const current = ref<TicketItem | null>(null)
const targetAssignee = ref<number | undefined>(undefined)
const adoptNote = ref('')
const adopting = ref(false)
// AI 建议只是参考：报单时专业组未定，一线点「生成建议」后选定真实组再分派，
// 可以采纳建议也可以自行改。所有候选人都跟着这个组走。
const selectedGroup = ref<string | undefined>(undefined)

// 处理人一律是二线专家，且按「当前选定专业组」过滤——一线是分派操作人，不当处理人。
// 五类各管一类：改组后可选专家立即跟着换，AI 判错时一线可自行纠正。
// 未绑定组别的二线历史账号也列出，避免老账号完全无法被指派。
const availableAssignees = computed(() => {
  const group = selectedGroup.value
  return secondLineOnly.value.filter((a) => !a.expert_group || a.expert_group === group)
})

// 一线手动点候选分组 / 改下拉时切换，并清掉不属于新组的处理人。
function selectGroup(code: string | undefined): void {
  selectedGroup.value = code
  if (targetAssignee.value && !availableAssignees.value.some((a) => a.id === targetAssignee.value)) {
    targetAssignee.value = undefined
  }
}

// 权限类单的分组锁在「账号权限」组：红线要求账号问题必须二线处理，放它改到桌面/网络
// 组会得到一张二线退不回、又必须由二线处理的死单。后端 adopt 同样校验。
const permissionLocked = computed(
  () => current.value?.is_permission === 1 || recommendation.value?.is_permission === true
)

async function openRecommend(row: TicketItem): Promise<void> {
  current.value = row
  recommendation.value = null
  targetAssignee.value = undefined
  adoptNote.value = ''
  // 报单时未定组，不预设成 unassigned（下拉里没有这个选项）；等推荐返回后
  // 由一线确认：权限类锁账号组，普通单默认取建议组，均可再改。
  selectedGroup.value = undefined
  drawerVisible.value = true
  recommendLoading.value = true
  try {
    const result = await ticketApi.recommend(row.id)
    recommendation.value = result
    // 权限类单锁定账号权限组：放它改到别的组会造出"二线不能退回一线、又不该处理
    // 账号问题"的死单，所以这里连同下拉一起锁住（后端 adopt 也校验）
    if (result.is_permission) {
      selectedGroup.value = 'account'
    } else if (result.group_code) {
      selectedGroup.value = result.group_code
    }
    // 权限类单预选本组二线：一线点不下去，主管也要少点一次
    const groupSecondLine = availableAssignees.value.filter((a) => a.role_code === 'secondline')
    if (result.is_permission && groupSecondLine.length === 1) {
      targetAssignee.value = groupSecondLine[0].id
    }
    await Promise.all([load(), refreshAll()])
  } finally {
    recommendLoading.value = false
  }
}

async function adopt(): Promise<void> {
  if (!current.value) return
  if (!selectedGroup.value) {
    ElMessage.warning('请先确认专业组：采纳 AI 建议或自行选择')
    return
  }
  if (!targetAssignee.value) {
    ElMessage.warning('请选择处理人')
    return
  }
  adopting.value = true
  try {
    // 定组发生在采纳这一步：把一线确认的组显式传给后端（后端禁止传 unassigned）
    await ticketApi.adopt(current.value.id, {
      assignee_id: targetAssignee.value,
      group_code: selectedGroup.value,
      action: current.value.status === 'pending' ? 'adopt' : 'reassign',
      note:
        adoptNote.value ||
        (current.value.group_code === 'unassigned'
          ? `一线确认分派至${groups.value.find((g) => g.dict_key === selectedGroup.value)?.dict_value ?? selectedGroup.value}`
          : undefined),
    })
    ElMessage.success('已分派，二线可在「二线复核 → 待二线处理」看到')
    drawerVisible.value = false
    await Promise.all([load(), refreshAll()])
  } finally {
    adopting.value = false
  }
}

// ---------------- 处理流转（补齐 assigned→回复→待复核） ----------------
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
    ElMessage.warning('请填写处理/回复内容')
    return
  }
  handleSubmitting.value = true
  try {
    // reply 接受 assigned 与 processing，直接把工单推进到「已回复」
    await ticketApi.reply(handleRow.value.id, replyContent.value.trim())
    ElMessage.success('已回复，工单进入待报单人确认')
    handleVisible.value = false
    await Promise.all([load(), refreshAll()])
  } finally {
    handleSubmitting.value = false
  }
}

// ---------------- 详情抽屉 ----------------
const detailVisible = ref(false)
const detail = ref<TicketDetail | null>(null)

async function openDetail(row: TicketItem): Promise<void> {
  detailVisible.value = true
  detail.value = null
  detail.value = await ticketApi.detail(row.id)
}

// ---------------- 同源批次 ----------------
const scanning = ref(false)

async function scan(): Promise<void> {
  scanning.value = true
  try {
    const created = await ticketApi.scanBatches()
    ElMessage.success(created.length ? `发现 ${created.length} 个同源批次，待确认` : '暂无新的同源批次')
    await Promise.all([load(), refreshAll()])
  } finally {
    scanning.value = false
  }
}

const batchDialog = ref(false)
const batchTarget = ref<BatchItem | null>(null)
const batchAssignee = ref<number | undefined>(undefined)
const batchNote = ref('')
const batchSubmitting = ref(false)

function openConfirm(batch: BatchItem): void {
  batchTarget.value = batch
  batchAssignee.value = undefined
  batchNote.value = ''
  batchDialog.value = true
}

async function doConfirm(): Promise<void> {
  if (!batchTarget.value) return
  batchSubmitting.value = true
  try {
    await ticketApi.confirmBatch({
      batch_id: batchTarget.value.id,
      action: 'confirm',
      assignee_id: batchAssignee.value,
      note: batchNote.value || undefined,
    })
    ElMessage.success('已确认合并')
    batchDialog.value = false
    await Promise.all([load(), refreshAll()])
  } finally {
    batchSubmitting.value = false
  }
}

async function dismissBatch(batch: BatchItem): Promise<void> {
  await ElMessageBox.confirm(`忽略批次 ${batch.batch_no}？批次内工单会回到独立处理。`, '忽略批次', {
    type: 'warning',
    confirmButtonText: '忽略',
    cancelButtonText: '取消',
  })
  await ticketApi.confirmBatch({ batch_id: batch.id, action: 'dismiss', note: '一线判定非同源' })
  ElMessage.success('已忽略')
  await Promise.all([load(), refreshAll()])
}
</script>

<template>
  <div class="sd-page">
    <!-- 统计 -->
    <el-row :gutter="12" class="stats">
      <el-col :span="6">
        <el-card shadow="never" class="stat">
          <div class="stat-label">待分派</div>
          <div class="stat-value">{{ stats.pending }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat warn">
          <div class="stat-label">权限类待转二线</div>
          <div class="stat-value">{{ stats.permission_pending }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat">
          <div class="stat-label">候选批次</div>
          <div class="stat-value">{{ stats.candidate_batches }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat">
          <div class="stat-label">待复核</div>
          <div class="stat-value">{{ stats.reviewing }}</div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 同源批次 -->
    <el-card shadow="never" class="sd-card batch-card">
      <template #header>
        <div class="batch-head">
          <div>
            <span class="batch-title">同源批量合并</span>
            <span class="batch-sub">按「专业组 + 园区 + 现象关键词」归并，只产候选；确认后才合并（人工确认点）</span>
          </div>
          <div class="batch-actions">
            <el-button :loading="scanning" @click="scan">扫描同源批次</el-button>
          </div>
        </div>
      </template>

      <el-empty v-if="batches.length === 0" description="暂无待确认批次，点「扫描同源批次」按当前待分派工单归并" :image-size="60" />
      <div v-for="batch in batches" :key="batch.id" class="batch-item">
        <div class="batch-info">
          <el-tag type="warning" effect="plain">{{ batch.batch_no }}</el-tag>
          <span class="batch-group">{{ batch.group_name }}</span>
          <span class="batch-meta">{{ batch.campus ?? '跨园区' }} · {{ batch.ticket_count }} 单 · {{ formatTime(batch.window_start) }} ~ {{ formatTime(batch.window_end) }}</span>
        </div>
        <div class="batch-actions">
          <el-button size="small" type="primary" @click="openConfirm(batch)">确认合并</el-button>
          <el-button size="small" @click="dismissBatch(batch)">忽略</el-button>
        </div>
      </div>
    </el-card>

    <!-- 工单列表 -->
    <el-card shadow="never" class="sd-card list-card">
      <div class="sd-toolbar">
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 130px">
          <el-option v-for="(label, key) in STATUS_LABEL" :key="key" :label="label" :value="key" />
        </el-select>
        <el-select v-model="filters.group_code" placeholder="全部专业组" clearable style="width: 140px">
          <el-option v-for="g in groups" :key="g.dict_key" :label="g.dict_value" :value="g.dict_key" />
        </el-select>
        <el-select v-model="filters.is_permission" placeholder="全部类型" clearable style="width: 130px">
          <el-option label="权限类" :value="1" />
          <el-option label="普通类" :value="0" />
        </el-select>
        <el-select v-model="filters.redirected" placeholder="全部来源" clearable style="width: 140px">
          <el-option label="只看错分退回" :value="1" />
          <el-option label="排除错分退回" :value="0" />
        </el-select>
        <el-input v-model="filters.keyword" placeholder="标题 / 工单号" clearable style="width: 200px" @keyup.enter="reset" />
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
        <el-button @click="resetFilters">重置</el-button>
      </div>

      <el-alert
        v-if="permissionCount > 0"
        type="warning"
        :closable="false"
        show-icon
        :title="`当前页有 ${permissionCount} 张权限类工单：必须转二线，一线不可采纳推荐结果`"
        class="tip"
      />

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="ticket_no" label="工单号" width="160" />
        <el-table-column prop="title" label="标题" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <TicketReworkTag kind="redirected" :flag="row.is_redirected" :status="row.status" />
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
        <el-table-column prop="reporter_campus" label="园区" width="90" />
        <el-table-column prop="assignee_name" label="处理人" width="100">
          <template #default="{ row }">{{ row.assignee_name ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="STATUS_TAG[row.status]" size="small">{{ STATUS_LABEL[row.status] }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="140">
          <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'pending' || row.status === 'assigned'"
              link
              type="primary"
              @click="openRecommend(row)"
            >
              {{ row.status === 'pending' ? '推荐' : '改派' }}
            </el-button>
            <el-button
              v-if="row.status === 'assigned' || row.status === 'processing'"
              link
              type="success"
              @click="openHandle(row)"
            >
              回复
            </el-button>
            <el-button link @click="openDetail(row)">详情</el-button>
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

    <!-- 推荐抽屉 -->
    <el-drawer v-model="drawerVisible" title="分派建议" size="560px">
      <div v-if="current" class="drawer-body">
        <div class="drawer-ticket">
          <div class="drawer-no">{{ current.ticket_no }}</div>
          <div class="drawer-title">{{ current.title }}</div>
          <div class="drawer-desc">{{ current.description || '（无描述）' }}</div>
          <div class="drawer-tags">
            <el-tag size="small">{{ current.group_name }}</el-tag>
            <el-tag v-if="current.is_permission === 1" type="danger" size="small" effect="plain">权限类</el-tag>
            <el-tag size="small" type="info" effect="plain">{{ current.reporter_campus ?? '未填园区' }}</el-tag>
          </div>
        </div>

        <el-skeleton v-if="recommendLoading" :rows="4" animated />

        <template v-else-if="recommendation">
          <el-alert
            :type="recommendation.force_second_line ? 'warning' : 'success'"
            :closable="false"
            show-icon
            :title="recommendation.reason"
            class="rec-alert"
          />
          <div class="rec-meta">
            <span>AI 建议分组：<b>{{ recommendation.group_name ?? '无匹配' }}</b></span>
            <span>置信度：<b>{{ recommendation.confidence }}%</b></span>
            <span class="muted">规则基线 rules-v1（阶段二替换为混合检索）</span>
          </div>
          <el-alert
            type="info"
            :closable="false"
            show-icon
            title="AI 建议仅供参考，并非百分百正确。若判断分组或处理人不当，可直接修改，按你的判断分派。"
            class="rec-alert"
          />

          <div class="block-title">候选分组（点击选用）</div>
          <div v-if="permissionLocked" class="form-tip">
            权限类工单固定走「账号权限」组，候选分组仅供查看，不可改选
          </div>
          <div class="cand-list">
            <el-tag
              v-for="c in recommendation.candidates"
              :key="c.group_code"
              :type="c.group_code === selectedGroup ? 'primary' : 'info'"
              effect="plain"
              :class="['cand-clickable', permissionLocked ? 'cand-locked' : '']"
              @click="permissionLocked ? undefined : selectGroup(c.group_code)"
            >
              {{ c.group_name }} · {{ c.score }} 分
            </el-tag>
            <span v-if="recommendation.candidates.length === 0" class="muted">关键词未命中，需手工选择分组</span>
          </div>

          <div class="block-title">历史方案命中（{{ recommendation.history.length }}）</div>
          <el-empty v-if="recommendation.history.length === 0" description="同组暂无已关闭的相似工单" :image-size="48" />
          <div v-for="h in recommendation.history" :key="h.id" class="history-item">
            <div class="history-head">
              <span class="history-no">{{ h.ticket_no }}</span>
              <span class="history-title">{{ h.title }}</span>
            </div>
            <div class="history-reply">{{ h.reply_excerpt || '（无回复摘要）' }}</div>
          </div>

          <el-divider />

          <el-form label-width="88px">
            <el-form-item label="操作人">
              <el-input :model-value="operatorName" readonly class="operator-input" />
              <div class="form-hint">操作人是执行本次分派的当前登录账号，系统自动记录</div>
            </el-form-item>
            <el-form-item label="专业组">
              <el-select
                :model-value="selectedGroup"
                :disabled="permissionLocked"
                placeholder="选择专业组"
                style="width: 100%"
                @update:model-value="selectGroup"
              >
                <el-option v-for="g in groups" :key="g.dict_key" :label="g.dict_value" :value="g.dict_key" />
              </el-select>
              <div class="form-hint">
                {{
                  permissionLocked
                    ? '权限类工单固定由「账号权限」组处理，不能改派到其他组'
                    : '报单时未定组：采纳 AI 建议或自行选择，确认后才会写入工单'
                }}
              </div>
            </el-form-item>
            <el-form-item label="处理人">
              <el-select v-model="targetAssignee" placeholder="选择处理人" style="width: 100%">
                <el-option
                  v-for="a in availableAssignees"
                  :key="a.id"
                  :label="`${a.name}（${a.role_name}）`"
                  :value="a.id"
                />
              </el-select>
              <div v-if="recommendation.is_permission" class="form-tip">
                权限类工单只能指派给二线工程师（账号/权限变更永远人工处理）
              </div>
            </el-form-item>
            <el-form-item label="备注">
              <el-input v-model="adoptNote" type="textarea" :rows="2" placeholder="选填：为什么这样分派" maxlength="500" />
            </el-form-item>
          </el-form>
        </template>

      </div>

      <template #footer>
        <el-button @click="drawerVisible = false">取消</el-button>
        <el-button type="primary" :loading="adopting" :disabled="!current" @click="adopt">
          {{ current?.status === 'pending' ? '确认分派' : '确认改派' }}
        </el-button>
      </template>
    </el-drawer>

    <!-- 详情抽屉 -->
    <el-drawer v-model="detailVisible" title="工单详情" size="520px">
      <template v-if="detail">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="工单号">{{ detail.ticket_no }}</el-descriptions-item>
          <el-descriptions-item label="标题">{{ detail.title }}</el-descriptions-item>
          <el-descriptions-item label="描述">{{ detail.description || '—' }}</el-descriptions-item>
          <el-descriptions-item label="专业组">{{ detail.group_name }}</el-descriptions-item>
          <el-descriptions-item label="类型">
            <el-tag v-if="detail.is_permission === 1" type="danger" size="small" effect="plain">权限类</el-tag>
            <span v-else>普通</span>
          </el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="STATUS_TAG[detail.status]" size="small">{{ STATUS_LABEL[detail.status] }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="提单人">{{ detail.reporter_name ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="处理人">{{ detail.assignee_name ?? '—' }}</el-descriptions-item>
        </el-descriptions>

        <div class="block-title">事件流（append-only）</div>
        <el-timeline>
          <el-timeline-item
            v-for="e in detail.events"
            :key="e.id"
            :timestamp="formatTime(e.create_at)"
            placement="top"
          >
            <div class="event-head">
              <b>{{ ACTION_LABEL[e.action] ?? e.action }}</b>
            </div>
            <div v-if="e.payload" class="event-payload">
              <span v-if="e.payload.operator_name">操作人：{{ e.payload.operator_name }}</span>
              <span v-if="e.payload.assignee_name">处理人：{{ e.payload.assignee_name }}</span>
              <span v-else-if="!e.payload.operator_name && e.operator_name">操作人：{{ e.operator_name }}</span>
              <span v-if="e.payload.from">状态：{{ STATUS_LABEL[String(e.payload.from)] }} → {{ STATUS_LABEL[String(e.payload.to)] }}</span>
              <span v-if="e.payload.effective !== undefined">有效性：{{ e.payload.effective ? '有效' : '无效' }}</span>
              <span v-if="e.payload.reason">原因：{{ e.payload.reason }}</span>
              <span v-if="e.payload.suggest_group_name">建议组：{{ e.payload.suggest_group_name }}</span>
              <span v-if="e.payload.suggest_assignee_name">建议人：{{ e.payload.suggest_assignee_name }}</span>
            </div>
            <div v-if="!e.payload && e.operator_name" class="event-payload">
              <span>操作人：{{ e.operator_name }}</span>
            </div>
            <div v-if="e.summary" class="event-summary">{{ e.summary }}</div>
          </el-timeline-item>
        </el-timeline>
      </template>
      <el-skeleton v-else :rows="6" animated />
    </el-drawer>

    <!-- 批次确认 -->
    <el-dialog v-model="batchDialog" title="同源批量合并确认" width="440px">
      <el-alert
        v-if="batchTarget"
        type="warning"
        :closable="false"
        show-icon
        :title="`${batchTarget.batch_no} · ${batchTarget.group_name} · ${batchTarget.ticket_count} 单`"
        :description="`合并后这些工单会一起指派给同一处理人；不选处理人则只合并、仍留在待分派。`"
        class="tip"
      />
      <el-form label-width="80px">
        <el-form-item label="处理人">
          <el-select v-model="batchAssignee" placeholder="选填，仅二线工程师" clearable style="width: 100%">
            <el-option
              v-for="a in secondLineOnly"
              :key="a.id"
              :label="`${a.name}（${a.role_name}）`"
              :value="a.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="batchNote" type="textarea" :rows="2" maxlength="500" placeholder="如：同一台打印机，合并处理" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="batchDialog = false">取消</el-button>
        <el-button type="primary" :loading="batchSubmitting" @click="doConfirm">确认合并</el-button>
      </template>
    </el-dialog>

    <!-- 处理回复 -->
    <el-dialog v-model="handleVisible" title="填写处理 / 回复方案" width="560px" destroy-on-close>
      <div v-if="handleRow" class="handle-head">
        <div class="drawer-no">{{ handleRow.ticket_no }}</div>
        <div class="drawer-title">{{ handleRow.title }}</div>
      </div>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="写明实际处理方案或按历史方案回复。提交后工单进入「待报单人确认」，由报单人验收。"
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
      <div class="block-title">同类历史回复参考（点「采用」填入，可再修改）</div>
      <div v-if="historyLoading" class="muted">加载中…</div>
      <div v-else-if="historyReplies.length === 0" class="muted">暂无同类已闭环工单的回复参考</div>
      <div v-for="h in historyReplies" :key="h.id" class="history-item">
        <div class="history-head">
          <span class="history-no">{{ h.ticket_no }}</span>
          <span class="history-title">{{ h.title }}</span>
          <el-button
            link
            type="primary"
            style="margin-left: auto"
            :disabled="!h.reply_excerpt"
            @click="adoptHistoryReply(h)"
          >
            采用
          </el-button>
        </div>
        <div class="history-reply">{{ h.reply_excerpt || '（无回复摘要）' }}</div>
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
  </div>
</template>

<style scoped>
.stats {
  margin-bottom: var(--sd-gap);
}

.stat {
  border-radius: var(--sd-radius-lg);
}

.stat.warn .stat-value {
  color: var(--sd-danger);
}

.stat-label {
  color: var(--sd-text-sub);
  font-size: 12px;
  margin-bottom: 6px;
}

.stat-value {
  font-size: 24px;
  font-weight: 600;
}

.batch-card {
  margin-bottom: var(--sd-gap);
}

.batch-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.batch-title {
  font-weight: 600;
  margin-right: 8px;
}

.batch-sub {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.batch-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  margin-bottom: 8px;
}

.batch-info {
  display: flex;
  align-items: center;
  gap: 10px;
}

.batch-group {
  font-weight: 600;
}

.batch-meta {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.batch-actions {
  display: flex;
  gap: 8px;
}

.tip {
  margin-bottom: 12px;
}

.muted {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.drawer-body {
  padding-bottom: 8px;
}

.drawer-ticket {
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
  padding: 12px;
  margin-bottom: 14px;
}

.drawer-no {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.drawer-title {
  font-size: 16px;
  font-weight: 600;
  margin: 4px 0;
}

.drawer-desc {
  color: var(--sd-text-sub);
  font-size: 13px;
  line-height: 1.7;
  margin-bottom: 8px;
}

.drawer-tags {
  display: flex;
  gap: 6px;
}

.rec-alert {
  margin-bottom: 10px;
}

.rec-meta {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 13px;
  margin-bottom: 8px;
}

.block-title {
  font-weight: 600;
  margin: 16px 0 8px;
}

.cand-list {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.cand-clickable {
  cursor: pointer;
}

.cand-clickable.cand-locked {
  cursor: not-allowed;
  opacity: 0.55;
}

.operator-input :deep(.el-input__wrapper) {
  background-color: var(--sd-bg);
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
  border-left: 3px solid var(--sd-primary-weak);
  padding: 6px 10px;
  margin-bottom: 8px;
}

.history-head {
  display: flex;
  gap: 8px;
  align-items: baseline;
}

.history-no {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.history-title {
  font-weight: 600;
}

.history-reply {
  color: var(--sd-text-sub);
  font-size: 12px;
  line-height: 1.7;
  margin-top: 4px;
}

.form-tip {
  color: var(--sd-danger);
  font-size: 12px;
  line-height: 1.6;
  margin-top: 4px;
}

.form-hint {
  color: var(--sd-text-sub);
  font-size: 12px;
  line-height: 1.6;
  margin-top: 4px;
}

.event-head {
  font-size: 13px;
}

.event-payload {
  color: var(--sd-text-sub);
  font-size: 12px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 2px;
}

.event-summary {
  font-size: 12px;
  color: var(--sd-text-sub);
  line-height: 1.6;
  margin-top: 2px;
}

.handle-head {
  margin-bottom: 12px;
}
</style>
