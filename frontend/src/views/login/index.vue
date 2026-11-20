<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { useUserStore } from '@/stores/user'
import { openIndependentLogin } from '@/utils/auth'

const router = useRouter()
const route = useRoute()
const userStore = useUserStore()

const formRef = ref<FormInstance>()
const loading = ref(false)
const form = reactive({ username: '', password: '' })

const rules: FormRules = {
  username: [{ required: true, message: '请输入登录名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

// 演示账号：内网演示/验收时不用翻文档。真实部署环境应删掉这块，
// 账号清单本身就是攻击面。
// 按角色分组；二线明确标出各自负责的专业组，登录前就能分清五个人。
interface DemoAccount {
  label: string
  username: string
  password: string
}

const demoGroups: { title: string; accounts: DemoAccount[] }[] = [
  {
    title: '管理',
    accounts: [
      { label: '管理员', username: 'admin', password: 'Admin@123' },
      { label: '主管', username: 'supervisor', password: 'Smart@123' },
      { label: '只读', username: 'viewer', password: 'Smart@123' },
    ],
  },
  {
    title: '报单人 · 提交报修并验收自己的单',
    accounts: [
      { label: '报单人·张敏', username: 'reporter', password: 'Smart@123' },
      { label: '报单人·李娜', username: 'reporter02', password: 'Smart@123' },
      { label: '报单人·王磊', username: 'reporter03', password: 'Smart@123' },
    ],
  },
  {
    title: '一线 · 三人平级，共处理同一批',
    accounts: [
      { label: '一线A', username: 'frontline', password: 'Smart@123' },
      { label: '一线B', username: 'frontline02', password: 'Smart@123' },
      { label: '一线C', username: 'frontline03', password: 'Smart@123' },
    ],
  },
  {
    title: '二线 · 各管一类',
    accounts: [
      { label: '二线·桌面', username: 'secondline', password: 'Smart@123' },
      { label: '二线·网络', username: 'secondline02', password: 'Smart@123' },
      { label: '二线·应用', username: 'secondline03', password: 'Smart@123' },
      { label: '二线·账号', username: 'secondline04', password: 'Smart@123' },
      { label: '二线·硬件', username: 'secondline05', password: 'Smart@123' },
    ],
  },
]

function fill(account: DemoAccount): void {
  form.username = account.username
  form.password = account.password
}

async function submit(): Promise<void> {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  try {
    await userStore.login({ username: form.username, password: form.password })
    ElMessage.success(`欢迎回来，${userStore.profile?.name ?? ''}`)
    const redirect = (route.query.redirect as string) || '/'
    await router.replace(redirect)
  } catch {
    // 具体原因由请求层统一弹（用户名或密码错误 / 账号停用），这里只负责收尾
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login">
    <section class="intro">
      <div class="intro-inner">
        <div class="logo">
          <div class="logo-mark">枢</div>
          <div>
            <div class="logo-title">智枢 SmartDesk</div>
            <div class="logo-sub">制造业集团 IT 服务台智能体平台</div>
          </div>
        </div>

        <h1 class="slogan">让每一张工单<br />找到对的人</h1>
        <p class="desc">
          历史方案命中、专业组智能推荐、同源批量归并——一线调度在一个页面里完成分派与回复；
          账号与权限类工单强制转二线人工处理。
        </p>

        <ul class="points">
          <li>工单分派推荐 + 采纳留痕，改派一键回退</li>
          <li>权限类工单强制二线，不可自动执行</li>
          <li>知识问答引用可溯源，回答无依据会明说</li>
        </ul>
      </div>
    </section>

    <section class="panel">
      <div class="card">
        <h2 class="card-title">登录</h2>
        <p class="card-sub">使用服务台账号登录，权限由角色矩阵决定</p>

        <el-form ref="formRef" :model="form" :rules="rules" size="large" @keyup.enter="submit">
          <el-form-item prop="username">
            <el-input v-model="form.username" placeholder="登录名" autocomplete="username">
              <template #prefix><el-icon><User /></el-icon></template>
            </el-input>
          </el-form-item>
          <el-form-item prop="password">
            <el-input
              v-model="form.password"
              type="password"
              placeholder="密码"
              show-password
              autocomplete="current-password"
            >
              <template #prefix><el-icon><Lock /></el-icon></template>
            </el-input>
          </el-form-item>
          <el-button type="primary" class="submit" :loading="loading" @click="submit">
            登录
          </el-button>
        </el-form>

        <div class="demo">
          <div class="demo-title">演示账号（点击填入）</div>
          <div v-for="group in demoGroups" :key="group.title" class="demo-group">
            <div class="demo-group-title">{{ group.title }}</div>
            <div class="demo-list">
              <el-tag
                v-for="account in group.accounts"
                :key="account.username"
                class="demo-tag"
                effect="plain"
                @click="fill(account)"
              >
                {{ account.label }} · {{ account.username }}
              </el-tag>
            </div>
          </div>

          <div class="multi">
            <span class="multi-hint">
              一个标签页只放一个登录态。想同时演示报单人和一线，就各开一个登录位。
            </span>
            <el-button link type="primary" size="small" @click="openIndependentLogin">
              新开独立登录位
            </el-button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.login {
  display: grid;
  grid-template-columns: 1.1fr 0.9fr;
  height: 100%;
  background: var(--sd-bg);
}

.intro {
  background: linear-gradient(150deg, #0f1a2b 0%, #16294a 55%, #1f4b8f 100%);
  color: #e9f0fb;
  display: flex;
  align-items: center;
  padding: 64px;
}

.intro-inner {
  max-width: 520px;
}

.logo {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 56px;
}

.logo-mark {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: var(--sd-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 600;
  font-size: 18px;
}

.logo-title {
  font-size: 16px;
  font-weight: 600;
}

.logo-sub {
  font-size: 12px;
  color: #93a6c2;
}

.slogan {
  font-size: 40px;
  line-height: 1.25;
  margin: 0 0 20px;
  font-weight: 600;
  letter-spacing: 1px;
}

.desc {
  color: #a9bad3;
  line-height: 1.8;
  margin: 0 0 28px;
}

.points {
  margin: 0;
  padding-left: 18px;
  color: #c3d0e4;
  line-height: 2;
  font-size: 13px;
}

.panel {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32px;
}

.card {
  width: 380px;
  background: var(--sd-panel);
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius-lg);
  box-shadow: var(--sd-shadow);
  padding: 32px;
}

.card-title {
  margin: 0 0 6px;
  font-size: 22px;
}

.card-sub {
  margin: 0 0 24px;
  color: var(--sd-text-sub);
  font-size: 13px;
}

.submit {
  width: 100%;
}

.demo {
  margin-top: 24px;
  border-top: 1px dashed var(--sd-border);
  padding-top: 16px;
}

.demo-title {
  font-size: 12px;
  color: var(--sd-text-sub);
  margin-bottom: 10px;
}

.demo-group {
  margin-bottom: 12px;
}

.demo-group:last-child {
  margin-bottom: 0;
}

.demo-group-title {
  font-size: 11px;
  color: var(--sd-text-sub);
  margin-bottom: 6px;
}

.demo-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.demo-tag {
  cursor: pointer;
  font-size: 11px;
}

.multi {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--sd-border);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
}

.multi-hint {
  font-size: 11px;
  line-height: 1.7;
  color: var(--sd-text-sub);
  flex: 1 1 100%;
}

@media (max-width: 960px) {
  .login {
    grid-template-columns: 1fr;
  }

  .intro {
    display: none;
  }
}
</style>
