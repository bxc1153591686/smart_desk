<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import { useUserStore } from '@/stores/user'

const userStore = useUserStore()
const router = useRouter()

const profile = computed(() => userStore.profile)

interface ModuleItem {
  title: string
  desc: string
  path: string
  group: string
}

// 与侧边菜单同源：直接从路由表推导，避免"菜单有入口、工作台卡片却没列出来"。
const modules = computed<ModuleItem[]>(() => {
  const root = router.options.routes.find((r) => r.path === '/')
  const out: ModuleItem[] = []
  for (const route of root?.children ?? []) {
    const meta = route.meta ?? {}
    if (meta.hidden || !meta.group || route.path === 'dashboard') continue
    const permission = meta.permission as string | undefined
    if (permission && !userStore.hasPerm(permission)) continue
    out.push({
      title: (meta.title as string) ?? route.path,
      desc: (meta.desc as string) ?? '',
      path: `/${route.path}`,
      group: meta.group as string,
    })
  }
  return out
})

const visibleModules = modules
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
      <el-col v-for="item in visibleModules" :key="item.path" :span="8" class="col">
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
