<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { systemApi } from '@/api/system'
import { ticketApi, type Assignee, type BatchItem, type RecommendResult, type TicketDetail, type TicketItem, type TicketStats } from '@/api/ticket'
import type { DictItem } from '@/api/types'
import { usePagination } from '@/composables/usePagination'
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
  effectiveness: '有效性回填',
  batch_merge: '并入批次',
  close: '关闭',
}

const stats = ref<TicketStats>({ pending: 0, permission_pending: 0, candidate_batches: 0, reviewing: 0 })
const groups = ref<DictItem[]>([])
const assignees = ref<Assignee[]>([])
const batches = ref<BatchItem[]>([])

const filters = reactive({
  status: 'pending' as string | undefined,
  group_code: undefined as string | undefined,
  keyword: '',
  is_permission: undefined as number | undefined,
})

const { page, pageSize, total, rows, loading, load, reset } = usePagination<TicketItem>((p, size) =>
  ticketApi.list({
    page: p,
    page_size: size,
    status: filters.status,
    group_code: filters.group_code,
    keyword: filters.keyword || undefined,
    is_permission: filters.is_permission,
  }),
)

const secondLineOnly = computed(() => assignees.value.filter((a) => a.role_code === 'secondline'))
const permissionCount = computed(() => rows.value.filter((r) => r.is_permission === 1).length)

async function refreshAll(): Promise<void> {
  const [s, b] = await Promise.all([ticketApi.stats(), ticketApi.batches('candidate')])
  stats.value = s
  batches.value = b
}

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

const availableAssignees = computed(() =>
  recommendation.value?.is_permission ? secondLineOnly.value : assignees.value,
)

async function openRecommend(row: TicketItem): Promise<void> {
  current.value = row
  recommendation.value = null
  targetAssignee.value = undefined
  adoptNote.value = ''
  drawerVisible.value = true
  recommendLoading.value = true
  try {
    const result = await ticketApi.recommend(row.id)
    recommendation.value = result
    // 权限类单预选二线：一线点不下去，主管也要少点一次
    if (result.is_permission && secondLineOnly.value.length === 1) {
      targetAssignee.value = secondLineOnly.value[0].id
    }
    await Promise.all([load(), refreshAll()])
  } finally {
    recommendLoading.value = false
  }
}

async function adopt(): Promise<void> {
  if (!current.value || !targetAssignee.value) {
    ElMessage.warning('请选择处理人')
    return
  }
  adopting.value = true
  try {
    await ticketApi.adopt(current.value.id, {
      assignee_id: targetAssignee.value,
      group_code: recommendation.value?.group_code ?? undefined,
      action: current.value.status === 'pending' ? 'adopt' : 'reassign',
      note: adoptNote.value || undefined,
    })
    ElMessage.success('已分派')
    drawerVisible.value = false
    await Promise.all([load(), refreshAll()])
  } finally {
    adopting.value = false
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

// ---------------- 新建工单 ----------------
const createVisible = ref(false)
const creating = ref(false)
const createForm = reactive({
  title: '',
  description: '',
  group_code: undefined as string | undefined,
  reporter_campus: 'EAST',
})

async function submitCreate(): Promise<void> {
  if (!createForm.title.trim()) {
    ElMessage.warning('请填写工单标题')
    return
  }
  creating.value = true
  try {
    const created = await ticketApi.create({
      title: createForm.title,
      description: createForm.description || undefined,
      group_code: createForm.group_code,
      reporter_campus: createForm.reporter_campus,
    })
    ElMessage.success(`已建单 ${created.ticket_no}`)
    createVisible.value = false
    createForm.title = ''
    createForm.description = ''
    createForm.group_code = undefined
    await Promise.all([load(), refreshAll()])
  } finally {
    creating.value = false
  }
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
        <el-input v-model="filters.keyword" placeholder="标题 / 工单号" clearable style="width: 200px" @keyup.enter="reset" />
        <el-button type="primary" @click="reset">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
        <div class="spacer" />
        <el-button type="primary" plain @click="createVisible = true">
          <el-icon><Plus /></el-icon>新建工单
        </el-button>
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
        <el-table-column prop="title" label="标题" min-width="200" show-overflow-tooltip />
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
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'pending' || row.status === 'assigned'"
              link
              type="primary"
              @click="openRecommend(row)"
            >
              {{ row.status === 'pending' ? '推荐' : '改派' }}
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
            <span>建议分组：<b>{{ recommendation.group_name ?? '无匹配' }}</b></span>
            <span>置信度：<b>{{ recommendation.confidence }}%</b></span>
            <span class="muted">规则基线 rules-v1（阶段二替换为混合检索）</span>
          </div>

          <div class="block-title">候选分组</div>
          <div class="cand-list">
            <el-tag
              v-for="c in recommendation.candidates"
              :key="c.group_code"
              :type="c.group_code === recommendation.group_code ? 'primary' : 'info'"
              effect="plain"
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

          <el-form label-width="80px">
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
          {{ current?.status === 'pending' ? '采纳并分派' : '改派' }}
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
              <span class="muted"> · {{ e.operator_name ?? '系统' }}</span>
            </div>
            <div v-if="e.payload" class="event-payload">
              <span v-if="e.payload.from">状态：{{ STATUS_LABEL[String(e.payload.from)] }} → {{ STATUS_LABEL[String(e.payload.to)] }}</span>
              <span v-if="e.payload.effective !== undefined">有效性：{{ e.payload.effective ? '有效' : '无效' }}</span>
              <span v-if="e.payload.reason">原因：{{ e.payload.reason }}</span>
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

    <!-- 新建工单 -->
    <el-dialog v-model="createVisible" title="新建工单（一线代录）" width="520px">
      <el-form label-width="80px">
        <el-form-item label="标题" required>
          <el-input v-model="createForm.title" placeholder="员工原话即可，如「上不去」" maxlength="200" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="createForm.description" type="textarea" :rows="3" maxlength="2000" />
        </el-form-item>
        <el-form-item label="专业组">
          <el-select v-model="createForm.group_code" placeholder="留空则按规则自动判定" clearable style="width: 100%">
            <el-option v-for="g in groups" :key="g.dict_key" :label="g.dict_value" :value="g.dict_key" />
          </el-select>
        </el-form-item>
        <el-form-item label="园区">
          <el-select v-model="createForm.reporter_campus" style="width: 100%">
            <el-option label="总部园区" value="HQ" />
            <el-option label="东区园区" value="EAST" />
            <el-option label="西区园区" value="WEST" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">提交</el-button>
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

.spacer {
  flex: 1;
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
</style>
