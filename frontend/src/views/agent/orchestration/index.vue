<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { agentApi, type AgentItem } from '@/api/agent'

const agents = ref<AgentItem[]>([])
const loading = ref(false)
const currentId = ref<string>('')
const saving = ref(false)
const prompt = ref('')
const temperature = ref<number | null>(null)
const modelName = ref<string>('')

const current = computed(() => agents.value.find((a) => a.agent_id === currentId.value) ?? null)

async function load(): Promise<void> {
  loading.value = true
  try {
    agents.value = await agentApi.list()
    if (!currentId.value && agents.value.length) select(agents.value[0])
    else if (currentId.value) {
      const fresh = agents.value.find((a) => a.agent_id === currentId.value)
      if (fresh) select(fresh)
    }
  } finally {
    loading.value = false
  }
}

function select(agent: AgentItem): void {
  currentId.value = agent.agent_id
  prompt.value = agent.system_prompt
  temperature.value = agent.temperature
  modelName.value = agent.model ?? ''
}

onMounted(load)

async function toggleEnabled(value: boolean): Promise<void> {
  if (!current.value) return
  await agentApi.update(current.value.agent_id, { enabled: value ? 1 : 0 })
  ElMessage.success(value ? '已启用' : '已停用：运行台将无法调用它')
  await load()
}

async function savePrompt(): Promise<void> {
  if (!current.value) return
  if (prompt.value.trim().length < 10) {
    ElMessage.warning('提示词太短，至少 10 个字符')
    return
  }
  saving.value = true
  try {
    await agentApi.update(current.value.agent_id, {
      system_prompt: prompt.value,
      temperature: temperature.value,
      model: modelName.value || null,
    })
    ElMessage.success('已保存，下次运行生效')
    await load()
  } finally {
    saving.value = false
  }
}

async function resetPrompt(): Promise<void> {
  if (!current.value) return
  await ElMessageBox.confirm(
    '将清空提示词、模型与温度三项覆盖，回到代码里的默认配置。流程图与工具绑定不受影响。',
    '恢复默认',
    { type: 'warning', confirmButtonText: '恢复' },
  )
  await agentApi.update(current.value.agent_id, { reset_overrides: true })
  ElMessage.success('已恢复默认')
  await load()
}

const ARCH_TAG: Record<string, string> = {
  react: 'ReAct',
  plan_execute: 'Plan & Execute',
  router: 'Router + Skill',
  rag: 'RAG',
  langgraph: 'LangGraph',
}

const KIND_COLOR: Record<string, string> = {
  agent: '#1f5fd6',
  llm: '#7a5af8',
  tool: '#0f9b8e',
  skill: '#d97706',
  node: '#4b5563',
}
</script>

<template>
  <div class="sd-page orch" v-loading="loading">
    <!-- 左：智能体清单 -->
    <aside class="list">
      <div class="list-head">
        <span>智能体</span>
        <span class="muted">{{ agents.filter((a) => a.enabled === 1).length }}/{{ agents.length }} 启用</span>
      </div>
      <div
        v-for="agent in agents"
        :key="agent.agent_id"
        class="item"
        :class="{ active: agent.agent_id === currentId, off: agent.enabled === 0 }"
        @click="select(agent)"
      >
        <div class="item-top">
          <span class="item-name">{{ agent.name }}</span>
          <el-tag size="small" effect="plain">{{ ARCH_TAG[agent.arch] ?? agent.arch }}</el-tag>
        </div>
        <div class="item-goal">{{ agent.goal }}</div>
        <div class="item-foot">
          <span class="mono muted">{{ agent.agent_id }}</span>
          <span v-if="agent.enabled === 0" class="off-tag">已停用</span>
        </div>
      </div>
    </aside>

    <!-- 右：详情 -->
    <section v-if="current" class="detail">
      <header class="detail-head">
        <div>
          <div class="title">
            {{ current.name }}
            <el-tag size="small" type="info" effect="plain">{{ current.arch_label }}</el-tag>
            <el-tag v-if="current.enabled === 0" size="small" type="danger">已停用</el-tag>
          </div>
          <div class="sub">{{ current.goal }}</div>
          <div class="scenario">典型输入：{{ current.scenario }}</div>
        </div>
        <div class="head-actions">
          <span class="muted">启用</span>
          <el-switch :model-value="current.enabled === 1" @change="(v: string | number | boolean) => toggleEnabled(Boolean(v))" />
        </div>
      </header>

      <!-- 流程图 -->
      <div class="block">
        <div class="block-title">执行流程</div>
        <div class="flow">
          <template v-for="(node, i) in current.flow" :key="node">
            <div class="flow-node">{{ node }}</div>
            <div v-if="i < current.flow.length - 1" class="flow-arrow">→</div>
          </template>
        </div>
        <div v-if="current.skills.length" class="flow-extra">
          可委派技能：
          <el-tag v-for="s in current.skills" :key="s" size="small" effect="plain" class="skill-tag">
            {{ s }}
          </el-tag>
        </div>
      </div>

      <!-- 工具契约 -->
      <div class="block">
        <div class="block-title">
          工具契约
          <span class="muted">（权限 → 参数 → handler 三段校验，reason 必填）</span>
        </div>
        <el-table :data="current.tools" size="small" border>
          <el-table-column label="工具" width="170">
            <template #default="{ row }">
              <div class="tool-name">{{ row.label }}</div>
              <div class="mono muted">{{ row.name }}</div>
            </template>
          </el-table-column>
          <el-table-column label="权限码" width="130">
            <template #default="{ row }">
              <span class="mono">{{ row.permission }}</span>
            </template>
          </el-table-column>
          <el-table-column label="读写" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.readonly ? 'info' : 'warning'">
                {{ row.readonly ? '只读' : '写·需确认' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="部署" width="150">
            <template #default="{ row }">
              <!-- 拆出去了但没启用是"待办"，不该按告警色显示；已启用才标绿 -->
              <el-tag v-if="row.deploy_label === 'MCP 服务'" size="small" type="success">
                {{ row.deploy_label }}
              </el-tag>
              <el-tag v-else-if="row.deploy === 'mcp'" size="small" type="warning">
                {{ row.deploy_label }}
              </el-tag>
              <span v-else class="muted">{{ row.deploy_label }}</span>
            </template>
          </el-table-column>
          <el-table-column label="参数" min-width="260">
            <template #default="{ row }">
              <div class="params">
                <span
                  v-for="p in row.params"
                  :key="p.name"
                  class="param"
                  :class="{ required: p.required }"
                  :title="p.desc"
                >
                  {{ p.name }}<span class="param-type">{{ p.type }}</span>
                </span>
              </div>
              <div class="muted tool-desc">{{ row.description }}</div>
            </template>
          </el-table-column>
        </el-table>
        <div class="confirm-line">
          <span class="muted">人工确认点：</span>
          <el-tag v-for="c in current.confirm_points" :key="c" size="small" type="warning" effect="plain">
            {{ c }}
          </el-tag>
        </div>
      </div>

      <!-- 提示词 -->
      <div class="block">
        <div class="block-title">
          提示词
          <el-tag v-if="current.prompt_is_default" size="small" type="info">代码默认</el-tag>
          <el-tag v-else size="small" type="success">已覆盖</el-tag>
          <span class="muted">（改这里不必发版；架构与工具改动仍要改代码）</span>
        </div>
        <el-input v-model="prompt" type="textarea" :rows="12" class="prompt-box" />
        <div class="prompt-foot">
          <div class="override">
            <span class="muted">模型覆盖</span>
            <el-input v-model="modelName" placeholder="留空用默认模型" style="width: 200px" />
            <span class="muted">温度</span>
            <el-input-number
              v-model="temperature"
              :min="0"
              :max="1"
              :step="0.1"
              :precision="1"
              controls-position="right"
              style="width: 110px"
            />
          </div>
          <div class="spacer" />
          <el-button @click="resetPrompt">恢复默认</el-button>
          <el-button type="primary" :loading="saving" @click="savePrompt">保存</el-button>
        </div>
        <div v-if="current.update_at" class="muted updated">
          最后修改：{{ current.update_at.replace('T', ' ').slice(0, 16) }}
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.orch {
  display: grid;
  grid-template-columns: 264px minmax(0, 1fr);
  gap: var(--sd-gap);
  align-items: start;
}

.list {
  background: var(--sd-panel);
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius-lg);
  overflow: hidden;
}

.list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  font-size: 13px;
  font-weight: 600;
  border-bottom: 1px solid var(--sd-border);
}

.item {
  padding: 11px 14px;
  cursor: pointer;
  border-bottom: 1px solid var(--sd-border);
  transition: background 0.15s;
}

.item:last-child {
  border-bottom: 0;
}

.item:hover {
  background: #fafbfd;
}

.item.active {
  background: var(--sd-primary-weak);
  box-shadow: inset 3px 0 0 var(--sd-primary);
}

.item.off {
  opacity: 0.68;
}

.item-top {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
}

/* 架构标签不参与收缩：'Router + Skill' 被折成两行会把卡片撑破 */
.item-top :deep(.el-tag) {
  flex-shrink: 0;
  font-size: 11px;
}

.item-name {
  min-width: 0;
  overflow: hidden;
  font-size: 14px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-goal {
  margin: 4px 0 6px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--sd-text-sub);
}

.item-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.off-tag {
  font-size: 11px;
  color: var(--sd-danger);
}

.muted {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
}

.detail {
  display: flex;
  flex-direction: column;
  gap: var(--sd-gap);
}

.detail-head,
.block {
  padding: 14px 16px;
  background: var(--sd-panel);
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius-lg);
}

.detail-head {
  display: flex;
  gap: 16px;
  align-items: flex-start;
  justify-content: space-between;
}

.title {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 17px;
  font-weight: 600;
}

.sub {
  margin-top: 6px;
  font-size: 13px;
  color: var(--sd-text);
}

.scenario {
  margin-top: 2px;
  font-size: 12px;
  color: var(--sd-text-sub);
}

.head-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  white-space: nowrap;
}

.block-title {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
  font-size: 13px;
  font-weight: 600;
}

.flow {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.flow-node {
  padding: 6px 12px;
  font-size: 12px;
  color: #1f3d73;
  background: var(--sd-primary-weak);
  border: 1px solid #cfe0ff;
  border-radius: 999px;
}

.flow-arrow {
  color: #9aa7b8;
}

.flow-extra {
  margin-top: 10px;
  font-size: 12px;
  color: var(--sd-text-sub);
}

.skill-tag {
  margin-left: 6px;
}

.tool-name {
  font-weight: 500;
}

.warn-text {
  font-size: 12px;
  color: #b45309;
}

.params {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 6px;
}

.param {
  display: inline-flex;
  gap: 3px;
  align-items: center;
  padding: 1px 6px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  color: #0f766e;
  background: #f0fbf9;
  border: 1px solid #cfeae5;
  border-radius: 4px;
}

/* 必填参数加 ★：契约里 reason 是必填，参数标签上要看得出来 */
.param.required::before {
  content: '★';
  font-size: 9px;
  color: var(--sd-danger);
}

.param-type {
  font-size: 10px;
  color: #7f8c9b;
}

.tool-desc {
  margin-top: 4px;
  line-height: 1.5;
}

.confirm-line {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  margin-top: 10px;
}

.prompt-box :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  line-height: 1.7;
}

.prompt-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-top: 10px;
}

.override {
  display: flex;
  gap: 8px;
  align-items: center;
}

.spacer {
  flex: 1;
}

.updated {
  margin-top: 8px;
}
</style>
