<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { modelApi, type ModelForm, type ModelItem } from '@/api/agent'
import { formatTime } from '@/utils/format'

const PROVIDERS: Record<string, { label: string; base: string; env: string }> = {
  dashscope: {
    label: 'DashScope（百炼）',
    base: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    env: 'DASHSCOPE_API_KEY',
  },
  deepseek: { label: 'DeepSeek', base: 'https://api.deepseek.com/v1', env: 'DEEPSEEK_API_KEY' },
  ollama: { label: 'Ollama（本地）', base: 'http://127.0.0.1:11434', env: '' },
}

const rows = ref<ModelItem[]>([])
const loading = ref(false)
const keyword = ref('')
const provider = ref<string | undefined>()

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await modelApi.list({
      keyword: keyword.value || undefined,
      provider: provider.value,
    })
  } finally {
    loading.value = false
  }
}

onMounted(load)

const enabledCount = computed(() => rows.value.filter((r) => r.enabled === 1).length)
const defaultModel = computed(() => rows.value.find((r) => r.is_default === 1))

// ---------------- 编辑 ----------------
const visible = ref(false)
const saving = ref(false)
const editingId = ref<number | null>(null)
const form = reactive<ModelForm>({
  provider: 'dashscope',
  model_name: '',
  display_name: '',
  base_url: '',
  api_key_env: '',
  is_default: 0,
  enabled: 1,
  extra: null,
})

function openCreate(): void {
  editingId.value = null
  Object.assign(form, {
    provider: 'dashscope',
    model_name: '',
    display_name: '',
    base_url: PROVIDERS.dashscope.base,
    api_key_env: PROVIDERS.dashscope.env,
    is_default: 0,
    enabled: 1,
    extra: null,
  })
  visible.value = true
}

function openEdit(row: ModelItem): void {
  editingId.value = row.id
  Object.assign(form, {
    provider: row.provider,
    model_name: row.model_name,
    display_name: row.display_name,
    base_url: row.base_url ?? '',
    api_key_env: row.api_key_env ?? '',
    is_default: row.is_default,
    enabled: row.enabled,
    extra: row.extra,
  })
  visible.value = true
}

/** 换服务商时把 base_url/密钥变量带过去，但不覆盖用户已经手填的值 */
function onProviderChange(next: string): void {
  const preset = PROVIDERS[next]
  if (!preset) return
  const prev = Object.values(PROVIDERS).some((p) => p.base === form.base_url)
  if (!form.base_url || prev) form.base_url = preset.base
  if (!form.api_key_env || Object.values(PROVIDERS).some((p) => p.env === form.api_key_env)) {
    form.api_key_env = preset.env
  }
}

async function save(): Promise<void> {
  if (form.model_name.trim().length < 2) {
    ElMessage.warning('调用名至少 2 个字符')
    return
  }
  if (!form.display_name.trim()) {
    ElMessage.warning('请填写展示名')
    return
  }
  saving.value = true
  try {
    const payload: ModelForm = {
      ...form,
      base_url: form.base_url?.trim() || null,
      api_key_env: form.api_key_env?.trim() || null,
    }
    if (editingId.value) {
      await modelApi.update(editingId.value, payload)
      ElMessage.success('已保存')
    } else {
      await modelApi.create(payload)
      ElMessage.success('已新增，默认关闭；确认可用后再启用')
    }
    visible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

// ---------------- 操作 ----------------
const testingId = ref<number | null>(null)
const testResult = ref<Record<number, { ok: boolean; text: string }>>({})

async function test(row: ModelItem): Promise<void> {
  testingId.value = row.id
  try {
    const res = await modelApi.test(row.id)
    testResult.value = {
      ...testResult.value,
      [row.id]: { ok: res.ok, text: `${res.message}（${res.cost_ms} ms）` },
    }
    if (res.ok) ElMessage.success(`${row.model_name} 可用`)
    else ElMessage.warning(`${row.model_name}：${res.message}`)
  } finally {
    testingId.value = null
  }
}

async function setDefault(row: ModelItem): Promise<void> {
  await modelApi.setDefault(row.id)
  ElMessage.success(`已将 ${row.display_name} 设为默认模型`)
  await load()
}

async function remove(row: ModelItem): Promise<void> {
  await ElMessageBox.confirm(
    `删除后「${row.display_name}」不再出现在模型选择器里。若智能体绑定了该模型，需要先改绑。`,
    '删除模型服务',
    { type: 'warning', confirmButtonText: '删除' },
  )
  await modelApi.remove(row.id)
  ElMessage.success('已删除')
  await load()
}
</script>

<template>
  <div class="sd-page">
    <div class="hint">
      <el-icon><Key /></el-icon>
      <span>
        密钥不进数据库：这里只保存环境变量名，运行时从 <code>.env</code> 读取。换机器改
        <code>.env</code> 即可，不用改库、不用发版。
      </span>
    </div>

    <div class="stat-row">
      <div class="stat-card">
        <div class="stat-label">模型</div>
        <div class="stat-value">{{ rows.length }}</div>
        <div class="stat-sub">启用 {{ enabledCount }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">默认模型</div>
        <div class="stat-value small">{{ defaultModel?.display_name ?? '未设置' }}</div>
        <div class="stat-sub">问答与智能体默认用它</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">密钥就绪</div>
        <div class="stat-value">{{ rows.filter((r) => r.api_key_ready).length }}</div>
        <div class="stat-sub">环境变量已配置</div>
      </div>
    </div>

    <div class="sd-card panel">
      <div class="sd-toolbar">
        <el-input
          v-model="keyword"
          placeholder="调用名或展示名"
          clearable
          style="width: 200px"
          @keyup.enter="load"
        />
        <el-select v-model="provider" placeholder="全部服务商" clearable style="width: 190px">
          <el-option v-for="(p, k) in PROVIDERS" :key="k" :label="p.label" :value="k" />
        </el-select>
        <el-button @click="load">查询</el-button>
        <div class="spacer" />
        <el-button type="primary" @click="openCreate">新增模型</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" stripe>
        <el-table-column label="模型" min-width="230">
          <template #default="{ row }">
            <div class="model-name">
              {{ row.display_name }}
              <el-tag v-if="row.is_default === 1" size="small" type="success">默认</el-tag>
              <el-tag v-if="row.enabled === 0" size="small" type="info">停用</el-tag>
            </div>
            <div class="muted mono">{{ row.model_name }}</div>
          </template>
        </el-table-column>
        <el-table-column label="服务商" width="170">
          <template #default="{ row }">
            {{ PROVIDERS[row.provider]?.label ?? row.provider }}
          </template>
        </el-table-column>
        <el-table-column label="接口地址" min-width="260" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="mono muted">{{ row.base_url || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="密钥" width="150">
          <template #default="{ row }">
            <template v-if="row.api_key_env">
              <el-tag size="small" :type="row.api_key_ready ? 'success' : 'danger'">
                {{ row.api_key_ready ? '已配置' : '未配置' }}
              </el-tag>
              <div class="muted mono">{{ row.api_key_env }}</div>
            </template>
            <span v-else class="muted">不需要</span>
          </template>
        </el-table-column>
        <el-table-column label="连通性" min-width="180">
          <template #default="{ row }">
            <div v-if="testResult[row.id]" :class="testResult[row.id].ok ? 'ok-text' : 'err-text'">
              {{ testResult[row.id].text }}
            </div>
            <span v-else class="muted">未测试</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="140">
          <template #default="{ row }">
            <span class="muted">{{ formatTime(row.create_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="320" fixed="right">
          <template #default="{ row }">
            <el-button
              size="small"
              :loading="testingId === row.id"
              @click="test(row)"
            >
              测试
            </el-button>
            <el-button
              size="small"
              :disabled="row.is_default === 1 || row.enabled === 0"
              @click="setDefault(row)"
            >
              设默认
            </el-button>
            <el-button size="small" @click="openEdit(row)">编辑</el-button>
            <el-button size="small" type="danger" plain @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="visible" :title="editingId ? '编辑模型服务' : '新增模型服务'" size="480px">
      <el-form label-width="96px" label-position="left">
        <el-form-item label="服务商">
          <el-select v-model="form.provider" style="width: 100%" @change="onProviderChange">
            <el-option v-for="(p, k) in PROVIDERS" :key="k" :label="p.label" :value="k" />
          </el-select>
        </el-form-item>
        <el-form-item label="调用名">
          <el-input v-model="form.model_name" placeholder="如 qwen-plus / deepseek-chat" />
          <div class="tip">必须与服务商文档里的 model 参数完全一致</div>
        </el-form-item>
        <el-form-item label="展示名">
          <el-input v-model="form.display_name" placeholder="如 Qwen-Plus（默认）" />
        </el-form-item>
        <el-form-item label="接口地址">
          <el-input v-model="form.base_url" placeholder="留空用服务商默认" />
        </el-form-item>
        <el-form-item label="密钥变量">
          <el-input v-model="form.api_key_env" placeholder="如 DASHSCOPE_API_KEY" />
          <div class="tip">只写变量名，值放 .env；本地 Ollama 留空</div>
        </el-form-item>
        <el-form-item label="启用">
          <el-switch :model-value="form.enabled === 1" @change="(v: boolean) => (form.enabled = v ? 1 : 0)" />
          <span class="tip inline">停用的模型不出现在问答与智能体的选择器里</span>
        </el-form-item>
        <el-form-item label="设为默认">
          <el-switch
            :model-value="form.is_default === 1"
            @change="(v: boolean) => (form.is_default = v ? 1 : 0)"
          />
          <span class="tip inline">全局只有一个默认模型</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.hint {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 10px 14px;
  margin-bottom: 14px;
  font-size: 13px;
  color: var(--sd-text-sub);
  background: var(--sd-primary-weak);
  border-radius: var(--sd-radius);
}

.hint code {
  padding: 0 4px;
  background: rgba(255, 255, 255, 0.7);
  border-radius: 4px;
}

.stat-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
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
  color: var(--sd-text);
}

.stat-value.small {
  font-size: 15px;
  line-height: 30px;
}

.stat-sub {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.panel {
  padding: 14px 16px 6px;
}

.sd-toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}

.spacer {
  flex: 1;
}

.model-name {
  display: flex;
  gap: 6px;
  align-items: center;
  font-weight: 500;
}

.muted {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.ok-text {
  font-size: 12px;
  color: var(--sd-success);
}

.err-text {
  font-size: 12px;
  color: var(--sd-danger);
}

.tip {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.tip.inline {
  margin-left: 10px;
}
</style>
