<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import { useUserStore } from '@/stores/user'

const userStore = useUserStore()
const router = useRouter()

const profile = computed(() => userStore.profile)

const modules = [
  { title: '报修验收台', desc: '我要报修、批量导入、验收闭环（有效关单/无效退回）', perm: 'ticket:confirm', path: '/ticket/confirm' },
  { title: '工单分派台', desc: '推荐、采纳、改派、同源批量合并确认', perm: 'ticket:assign', path: '/ticket/dispatch' },
  { title: '二线复核', desc: '待二线处理、回复提交复核、错分退回', perm: 'ticket:review', path: '/ticket/review' },
  { title: '知识问答', desc: '引用可溯源的检索增强问答', perm: 'kb:chat', path: '/knowledge/chat' },
  { title: '问答评估', desc: '用例运行、命中率与人工判定', perm: 'eval:run', path: '/knowledge/eval' },
  { title: '用户管理', desc: '账号 CRUD、角色分配、重置密码', perm: 'system:user', path: '/system/user' },
  { title: '角色权限', desc: '权限矩阵勾选，保存后重新登录生效', perm: 'system:role', path: '/system/role' },
]

const visibleModules = computed(() => modules.filter((m) => userStore.hasPerm(m.perm)))
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="hero">
      <div class="hero-main">
        <div>
          <div class="hello">你好，{{ profile?.name }}</div>
          <div class="sub">
            当前角色 <b>{{ profile?.role_name }}</b>，共 {{ profile?.perms?.length ?? 0 }} 个权限码。
            左侧菜单只显示你有权进入的页面。
          </div>
        </div>
        <el-tag v-if="userStore.isAdmin" type="danger" effect="plain">管理员</el-tag>
      </div>
    </el-card>

    <el-row :gutter="16" class="stats">
      <el-col :span="8">
        <el-card shadow="never">
          <div class="stat-label">可用模块</div>
          <div class="stat-value">{{ visibleModules.length }}</div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card shadow="never">
          <div class="stat-label">所属园区</div>
          <div class="stat-value">{{ profile?.campus ?? '未设置' }}</div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card shadow="never">
          <div class="stat-label">登录名</div>
          <div class="stat-value">{{ profile?.username }}</div>
        </el-card>
      </el-col>
    </el-row>

    <div class="section-title">你的可用模块</div>
    <el-row :gutter="16">
      <el-col v-for="item in visibleModules" :key="item.perm" :span="8" class="col">
        <el-card shadow="hover" class="module" @click="router.push(item.path)">
          <div class="module-title">{{ item.title }}</div>
          <div class="module-desc">{{ item.desc }}</div>
        </el-card>
      </el-col>
      <el-col v-if="visibleModules.length === 0" :span="24">
        <el-alert type="info" :closable="false" title="当前角色尚未分配业务模块权限，请联系管理员调整权限矩阵" />
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.hero {
  border-radius: var(--sd-radius-lg);
}

.hero-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.hello {
  font-size: 20px;
  font-weight: 600;
  margin-bottom: 8px;
}

.sub {
  color: var(--sd-text-sub);
  font-size: 13px;
}

.stats {
  margin-top: var(--sd-gap);
}

.stat-label {
  color: var(--sd-text-sub);
  font-size: 12px;
  margin-bottom: 6px;
}

.stat-value {
  font-size: 22px;
  font-weight: 600;
}

.section-title {
  margin: 20px 0 12px;
  font-weight: 600;
}

.col {
  margin-bottom: var(--sd-gap);
}

.module {
  cursor: pointer;
  border-radius: var(--sd-radius);
  height: 100%;
}

.module-title {
  font-weight: 600;
  margin-bottom: 6px;
}

.module-desc {
  color: var(--sd-text-sub);
  font-size: 12px;
  line-height: 1.7;
}
</style>
