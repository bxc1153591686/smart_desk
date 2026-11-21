<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import { ticketApi, type TicketDetail, type TicketImportCheck, type TicketImportResult, type TicketItem } from '@/api/ticket'
import TicketReworkTag from '@/components/TicketReworkTag.vue'
import { usePagination } from '@/composables/usePagination'
import { useTicketSync } from '@/composables/useTicketSync'
import { useUserStore } from '@/stores/user'
import { formatTime } from '@/utils/format'

const STATUS_LABEL: Record<string, string> = {
  pending: '待分派',
  assigned: '已分派',
  processing: '处理中',
  pending_confirm: '待我确认',
  closed: '已关闭',
}
const STATUS_TAG: Record<string, 'info' | 'warning' | 'primary' | 'success'> = {
  pending: 'info',
  assigned: 'warning',
  processing: 'warning',
  pending_confirm: 'primary',
  closed: 'success',
}

const userStore = useUserStore()
const isAdmin = computed(() => userStore.profile?.role_code === 'admin')

// 默认停在「待我确认」：报单人进来第一眼就是需要自己验收的单。
// 但切到别的菜单再回来 / F5，要停在上次看的标签，不能悄悄跳回默认——按账号存，避免串味。
const TAB_KEY = 'smartdesk:confirm-tab'
const tabStorageKey = () => `${TAB_KEY}:${userStore.profile?.id ?? 'anon'}`
const VALID_TABS = ['', 'pending_confirm', 'pending', 'assigned', 'closed']
function restoreTab(): string {
  if (typeof window === 'undefined') return 'pending_confirm'
  const saved = window.localStorage.getItem(tabStorageKey())
  return saved !== null && VALID_TABS.includes(saved) ? saved : 'pending_confirm'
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
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
  }),
)

// 二线回复/回填后，报单人的待确认队列自动刷新
useTicketSync(load)

onMounted(load)

// 标签一切换就记住当前标签并重新取数：切走再回来 / F5 停在上次看的队列。
watch(
  () => filters.status,
  (status) => {
    if (typeof window !== 'undefined') window.localStorage.setItem(tabStorageKey(), status)
    void reset()
  },
)

// ---------------- 验收 ----------------
const confirmVisible = ref(false)
const confirmLoading = ref(false)
const detail = ref<TicketDetail | null>(null)
const detailLoading = ref(false)
const current = ref<TicketItem | null>(null)
const form = reactive({ effective: true, reason: '', note: '' })

async function openConfirm(row: TicketItem): Promise<void> {
  current.value = row
  detail.value = null
  form.effective = true
  form.reason = ''
  form.note = ''
  confirmVisible.value = true
  detailLoading.value = true
  try {
    detail.value = await ticketApi.detail(row.id)
  } finally {
    detailLoading.value = false
  }
}

// 「详情」和「去验收」共用同一个弹窗，只是详情不强制要填验收结果
function openConfirmForDetail(row: TicketItem): void {
  void openConfirm(row)
}

// 处理人最后一条回复，作为验收依据展示
const lastReplyText = computed(() => {
  const replies = detail.value?.events.filter((e) => e.action === 'reply') ?? []
  return replies.length ? replies[replies.length - 1].summary ?? null : null
})

async function submitConfirm(): Promise<void> {
  if (!current.value) return
  if (!form.effective && !form.reason.trim()) {
    ElMessage.warning('反馈未解决时必须填写原因，方便处理人按反馈重做')
    return
  }
  confirmLoading.value = true
  try {
    await ticketApi.confirm(current.value.id, {
      effective: form.effective,
      reason: form.effective ? undefined : form.reason,
      note: form.note || undefined,
    })
    ElMessage.success(form.effective ? '已确认解决，工单闭环' : '已反馈未解决，退回原处理人重做')
    confirmVisible.value = false
    await reset()
  } finally {
    confirmLoading.value = false
  }
}

// ---------------- 提单 ----------------
const createVisible = ref(false)
const createLoading = ref(false)
const createForm = reactive({ title: '', description: '', reporter_campus: '' })

function openCreate(): void {
  createForm.title = ''
  createForm.description = ''
  createForm.reporter_campus = ''
  createVisible.value = true
}

async function submitCreate(): Promise<void> {
  if (!createForm.title.trim()) {
    ElMessage.warning('请填写工单标题')
    return
  }
  createLoading.value = true
  try {
    await ticketApi.create({
      title: createForm.title.trim(),
      description: createForm.description || undefined,
      reporter_campus: createForm.reporter_campus || undefined,
    })
    ElMessage.success('报修单已提交，服务台会尽快分派处理人')
    createVisible.value = false
    filters.status = 'pending'
    await reset()
  } finally {
    createLoading.value = false
  }
}

// ---------------- 批量导入 ----------------
// 与分派台原有的导入同源：逐行建单、按标题+描述查重、单行失败不影响整批。
// 差别只在入口和权限——这里归报修台（ticket:submit），导入的单一律归登录人本人。
interface ImportFileItem {
  uid: number
  file: File
  check: TicketImportCheck | null
  checking: boolean
  error: string | null
  result: TicketImportResult | null
}

const MAX_IMPORT_FILES = 10
const MAX_IMPORT_BYTES = 5 * 1024 * 1024
const importVisible = ref(false)
const importFiles = ref<ImportFileItem[]>([])
const importSeq = ref(0)
const checkingCount = computed(() => importFiles.value.filter((f) => f.checking).length)
const importAggregate = computed(() => {
  const results = importFiles.value.flatMap((f) => (f.result ? [f.result] : []))
  return {
    total: results.reduce((s, r) => s + r.total, 0),
    created: results.reduce((s, r) => s + r.created, 0),
    failed: results.reduce((s, r) => s + r.failed, 0),
    errors: importFiles.value.flatMap((f) =>
      (f.result?.errors ?? []).map((e) => ({ ...e, reason: `${f.file.name} 第 ${e.row} 行：${e.reason}` })),
    ),
  }
})
const importing = ref(false)

function openImport(): void {
  importFiles.value = []
  importVisible.value = true
}

function clearImportResults(): void {
  importFiles.value.forEach((f) => {
    f.result = null
  })
}

async function onPickChange(uploadFile: { raw: File }): Promise<void> {
  const file = uploadFile.raw
  if (!/\.(csv|xlsx|xlsm)$/i.test(file.name)) {
    ElMessage.warning('仅支持 .csv / .xlsx 文件，已忽略该文件')
    return
  }
  if (file.size > MAX_IMPORT_BYTES) {
    ElMessage.warning(`${file.name} 超过 5MB，请拆分后重试`)
    return
  }
  if (importFiles.value.some((f) => f.file.name === file.name && f.file.size === file.size)) {
    ElMessage.warning(`${file.name} 已在列表中，已忽略重复选择`)
    return
  }
  if (importFiles.value.length >= MAX_IMPORT_FILES) {
    ElMessage.warning(`一次最多选择 ${MAX_IMPORT_FILES} 个文件`)
    return
  }

  const item = reactive<ImportFileItem>({
    uid: ++importSeq.value,
    file,
    check: null,
    checking: true,
    error: null,
    result: null,
  })
  importFiles.value.push(item)
  clearImportResults()
  try {
    item.check = await ticketApi.checkImport(file)
    if (item.check.duplicates.length) {
      ElMessage.warning(`${file.name} 检测到 ${item.check.duplicates.length} 条重复，导入时会自动跳过`)
    }
  } catch (e) {
    item.error = `预检失败：${(e as { message?: string })?.message ?? '未知错误'}`
  } finally {
    item.checking = false
  }
}

function removeImportFile(uid: number): void {
  importFiles.value = importFiles.value.filter((f) => f.uid !== uid)
  clearImportResults()
}

async function doImport(): Promise<void> {
  if (!importFiles.value.length) {
    ElMessage.warning('请先选择文件')
    return
  }
  importing.value = true
  clearImportResults()
  let created = 0
  let failed = 0
  let skipped = 0
  try {
    for (const item of importFiles.value) {
      try {
        const result = await ticketApi.importTickets(item.file)
        item.result = result
        created += result.created
        failed += result.failed
        skipped += result.skipped_ticket_nos?.length ?? 0
      } catch (e) {
        item.error = `导入失败：${(e as { message?: string })?.message ?? '未知错误'}`
        failed += item.check?.total ?? 0
      }
    }
    const files = importFiles.value.length
    if (failed === 0) ElMessage.success(`${files} 个文件共导入 ${created} 张工单`)
    else if (skipped > 0) ElMessage.warning(`导入完成：成功 ${created}，跳过重复 ${skipped}，其他失败 ${failed - skipped}`)
    else ElMessage.warning(`导入完成：成功 ${created}，失败 ${failed}`)
    filters.status = 'pending'
    await reset()
  } finally {
    importing.value = false
  }
}

async function downloadTemplate(): Promise<void> {
  const blob = await ticketApi.downloadTemplate()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'ticket-import-template.csv'
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="sd-card">
      <div class="sd-toolbar">
        <el-radio-group v-model="filters.status">
          <el-radio-button value="">全部</el-radio-button>
          <el-radio-button value="pending_confirm">待我确认</el-radio-button>
          <el-radio-button value="pending">待分派</el-radio-button>
          <el-radio-button value="assigned">处理中</el-radio-button>
          <el-radio-button value="closed">已闭环</el-radio-button>
        </el-radio-group>
        <el-input
          v-model="filters.keyword"
          placeholder="搜索工单号 / 标题"
          clearable
          style="width: 220px"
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
        <el-dropdown split-button type="success" @click="openCreate">
          报修登记
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item @click="openCreate">单条报修</el-dropdown-item>
              <el-dropdown-item @click="openImport">批量导入</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        :title="isAdmin
          ? '管理员视角：可查看全部报修单并验收任意单。你代他人验收时，系统会记录「谁报的单、谁验的收」，事后可追溯。也可以点「报修登记」以本人身份提单。'
          : '只展示你本人提交的工单：服务台分派、工程师处理后会回到这里。确认解决即闭环；反馈未解决会带你的说明退回原工程师重做。'"
        class="tip"
      />

      <el-table :data="rows" v-loading="loading" stripe border>
        <el-table-column prop="ticket_no" label="工单号" width="150" />
        <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <TicketReworkTag :flag="row.is_returned" :status="row.status" />
            <span>{{ row.title }}</span>
          </template>
        </el-table-column>
        <el-table-column label="报单人" width="100">
          <template #default="{ row }">{{ row.reporter_name ?? '—' }}</template>
        </el-table-column>
        <el-table-column prop="group_name" label="专业组" width="110" />
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="STATUS_TAG[row.status] || 'info'" size="small">
              {{ STATUS_LABEL[row.status] || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="提单时间" width="150">
          <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'pending_confirm'"
              link
              type="primary"
              @click="openConfirm(row)"
            >
              去验收
            </el-button>
            <el-button link @click="openConfirmForDetail(row)">详情</el-button>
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

    <!-- 验收 / 详情 -->
    <el-dialog
      v-model="confirmVisible"
      :title="detail && detail.status === 'pending_confirm' ? '验收处理方案' : '工单详情'"
      width="600px"
      destroy-on-close
    >
      <el-skeleton v-if="detailLoading" :rows="5" animated />
      <template v-else-if="detail">
        <el-descriptions :column="2" border size="small" class="desc">
          <el-descriptions-item label="工单号">{{ detail.ticket_no }}</el-descriptions-item>
          <el-descriptions-item label="专业组">{{ detail.group_name }}</el-descriptions-item>
          <el-descriptions-item label="标题" :span="2">{{ detail.title }}</el-descriptions-item>
          <el-descriptions-item label="描述" :span="2">{{ detail.description || '—' }}</el-descriptions-item>
          <el-descriptions-item label="报单人">{{ detail.reporter_name ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="处理人">{{ detail.assignee_name ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="提单时间">{{ formatTime(detail.create_at) }}</el-descriptions-item>
        </el-descriptions>

        <el-alert
          v-if="isAdmin && detail.status === 'pending_confirm'"
          type="warning"
          :closable="false"
          show-icon
          :title="`注意：这张单由「${detail.reporter_name ?? '—'}」提交，你是以管理员身份代验。提交后系统会记录报单人与验收人，事后可追溯。`"
          class="tip"
        />

        <div class="reply-block">
          <div class="reply-title">处理人回复</div>
          <div class="reply-body">{{ lastReplyText || '（处理人尚未填写回复）' }}</div>
        </div>

        <el-form v-if="detail.status === 'pending_confirm'" label-width="96px" class="confirm-form">
          <el-form-item label="验收结果">
            <el-radio-group v-model="form.effective">
              <el-radio :value="true">已解决，确认闭环</el-radio>
              <el-radio :value="false">未解决，退回重做</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="!form.effective" label="反馈说明" required>
            <el-select
              v-model="form.reason"
              placeholder="选择或填写具体问题"
              filterable
              allow-create
              style="width: 100%"
            >
              <el-option label="问题依旧，没有改善" value="问题依旧，没有改善" />
              <el-option label="只解决了一部分" value="只解决了一部分" />
              <el-option label="按方案操作后报新错" value="按方案操作后报新错" />
              <el-option label="处理人未联系我核实" value="处理人未联系我核实" />
            </el-select>
          </el-form-item>
          <el-form-item label="补充说明">
            <el-input v-model="form.note" type="textarea" :rows="2" maxlength="500" placeholder="选填，可补充现场现象" />
          </el-form-item>
        </el-form>
      </template>

      <template #footer>
        <el-button @click="confirmVisible = false">关闭</el-button>
        <el-button
          v-if="detail && detail.status === 'pending_confirm'"
          type="primary"
          :loading="confirmLoading"
          @click="submitConfirm"
        >
          提交验收
        </el-button>
      </template>
    </el-dialog>

    <!-- 提单 -->
    <el-dialog v-model="createVisible" title="我要报修" width="560px" destroy-on-close>
      <el-form label-width="90px">
        <el-form-item label="标题" required>
          <el-input v-model="createForm.title" maxlength="200" placeholder="一句话说明问题，如：打印机无法连接" />
        </el-form-item>
        <el-form-item label="问题描述">
          <el-input
            v-model="createForm.description"
            type="textarea"
            :rows="4"
            placeholder="补充现象、发生时间、影响范围，便于准确分派"
          />
        </el-form-item>
        <el-form-item label="所在园区">
          <el-select v-model="createForm.reporter_campus" placeholder="选填" clearable style="width: 100%">
            <el-option label="总部园区" value="HQ" />
            <el-option label="东区园区" value="EAST" />
            <el-option label="西区园区" value="WEST" />
          </el-select>
        </el-form-item>
        <el-alert
          type="info"
          :closable="false"
          show-icon
          title="只需描述问题，不用选专业组。提交后由一线在服务台结合 AI 建议确定分派给哪个专业组。"
          class="tip"
        />
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createLoading" @click="submitCreate">提交报修单</el-button>
      </template>
    </el-dialog>

    <!-- 批量导入 -->
    <el-dialog v-model="importVisible" title="批量导入工单" width="620px" destroy-on-close>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="导入的工单全部归你本人名下，由你验收。支持 .csv / .xlsx，列：标题（必填）、描述、园区；专业组不用填，提交后由一线结合 AI 建议确定。"
        class="tip"
      />
      <div class="import-actions">
        <el-upload
          :auto-upload="false"
          :show-file-list="false"
          :on-change="onPickChange"
          accept=".csv,.xlsx,.xlsm"
          multiple
        >
          <el-button type="primary" plain>选择文件（可多选）</el-button>
        </el-upload>
        <el-button link type="primary" @click="downloadTemplate">下载模板</el-button>
        <span class="muted">最多 {{ MAX_IMPORT_FILES }} 个文件，单个不超过 5MB</span>
      </div>

      <div v-if="importFiles.length" class="import-file-list">
        <div v-for="item in importFiles" :key="item.uid" class="import-file-row">
          <el-tag closable disable-transitions type="info" @close="removeImportFile(item.uid)">
            {{ item.file.name }}
          </el-tag>
          <span v-if="item.checking" class="muted">正在检查是否已上传…</span>
          <span v-else-if="item.error" class="danger">{{ item.error }}</span>
          <template v-else-if="item.check">
            <span :class="item.check.duplicates.length ? 'warn-text' : 'ok'">
              预检 {{ item.check.total }} 条，重复 {{ item.check.duplicates.length }} 条
            </span>
            <span v-if="item.result" class="muted">
              成功 {{ item.result.created }} / 失败 {{ item.result.failed }}
            </span>
          </template>
        </div>
      </div>
      <div v-else class="muted import-file-empty">未选择文件</div>

      <template v-for="item in importFiles" :key="`detail-${item.uid}`">
        <div v-if="item.check?.duplicates.length" class="import-file-detail">
          <div class="import-file-detail-title">{{ item.file.name }} · 已上传的行</div>
          <div class="import-errors">
            <div v-for="d in item.check.duplicates" :key="d.row" class="import-error">
              第 {{ d.row }} 行「{{ d.title }}」→ 已存在 {{ d.ticket_no }}
            </div>
          </div>
        </div>
      </template>

      <template v-if="importAggregate.total">
        <el-divider content-position="left">导入结果（{{ importFiles.length }} 个文件）</el-divider>
        <el-descriptions :column="3" border size="small" class="import-summary">
          <el-descriptions-item label="数据行">{{ importAggregate.total }}</el-descriptions-item>
          <el-descriptions-item label="成功">
            <span class="ok">{{ importAggregate.created }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="失败">
            <span :class="{ danger: importAggregate.failed > 0 }">{{ importAggregate.failed }}</span>
          </el-descriptions-item>
        </el-descriptions>
        <div v-if="importAggregate.errors.length" class="import-errors">
          <div v-for="(e, i) in importAggregate.errors" :key="i" class="import-error">{{ e.reason }}</div>
        </div>
      </template>

      <template #footer>
        <el-button @click="importVisible = false">关闭</el-button>
        <el-button
          type="primary"
          :loading="importing"
          :disabled="!importFiles.length || checkingCount > 0"
          @click="doImport"
        >
          开始导入
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.sd-card {
  min-height: calc(100vh - 160px);
}

:deep(.el-table__inner-wrapper) {
  min-height: 280px;
}

.tip {
  margin-bottom: 12px;
}

.desc {
  margin-bottom: 14px;
}

.reply-block {
  border: 1px solid var(--sd-border);
  border-radius: 6px;
  padding: 10px 12px;
  margin-bottom: 14px;
  background: var(--sd-bg);
}

.reply-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--sd-primary);
  margin-bottom: 4px;
}

.reply-body {
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
}

.confirm-form {
  margin-top: 4px;
}

.import-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 4px 0;
}

.import-file-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 8px 0;
}

.import-file-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
}

.import-file-empty {
  margin: 8px 0;
  font-size: 13px;
}

.import-file-detail {
  margin: 8px 0;
}

.import-file-detail-title {
  font-size: 12px;
  color: var(--sd-text-sub);
  margin-bottom: 4px;
}

.warn-text {
  color: var(--sd-warning, #e6a23c);
}

.import-summary {
  margin-bottom: 10px;
}

.import-errors {
  max-height: 200px;
  overflow: auto;
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  padding: 6px 10px;
}

.import-error {
  font-size: 12px;
  color: var(--sd-danger);
  line-height: 1.8;
}

.ok {
  color: var(--sd-success, #529b2e);
}

.danger {
  color: var(--sd-danger);
}

.muted {
  color: var(--sd-text-sub);
  font-size: 12px;
}
</style>
