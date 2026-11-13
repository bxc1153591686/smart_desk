<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'

import { useUserStore } from '@/stores/user'

interface MenuItem {
  path: string
  title: string
  icon: string
}

interface MenuGroup {
  name: string
  items: MenuItem[]
}

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const collapsed = ref(false)

/**
 * 菜单直接从路由表推导：分组取 meta.group，权限取 meta.permission。
 * 不手写菜单数组，避免"加了路由没加菜单"和"菜单指向已删页面"两类低级问题。
 */
const menuGroups = computed<MenuGroup[]>(() => {
  const root = router.options.routes.find((r) => r.path === '/')
  const children = root?.children ?? []
  const groups: MenuGroup[] = []
  const index = new Map<string, MenuGroup>()

  for (const child of children) {
    const meta = child.meta ?? {}
    if (meta.hidden || !meta.group) continue
    const permission = meta.permission as string | undefined
    if (permission && !userStore.hasPerm(permission)) continue

    const groupName = meta.group as string
    let group = index.get(groupName)
    if (!group) {
      group = { name: groupName, items: [] }
      index.set(groupName, group)
      groups.push(group)
    }
    group.items.push({
      path: `/${child.path}`,
      title: (meta.title as string) ?? child.path,
      icon: (meta.icon as string) ?? 'Document',
    })
  }
  return groups
})

const activePath = computed(() => route.path)

const breadcrumb = computed(() => {
  const group = route.meta.group as string | undefined
  const title = route.meta.title as string | undefined
  return group && title ? [group, title] : title ? [title] : []
})

async function handleLogout(): Promise<void> {
  await ElMessageBox.confirm('退出后需要重新登录，确认退出吗？', '退出登录', {
    confirmButtonText: '退出',
    cancelButtonText: '取消',
    type: 'warning',
  })
  userStore.logout()
  router.replace({ name: 'login' })
}
</script>

<template>
  <el-container class="layout">
    <el-aside :width="collapsed ? 'var(--sd-aside-w-collapsed)' : 'var(--sd-aside-w)'" class="aside">
      <div class="brand">
        <div class="brand-mark">智</div>
        <div v-show="!collapsed" class="brand-text">
          <div class="brand-title">智服台</div>
          <div class="brand-sub">SmartDesk</div>
        </div>
      </div>

      <el-menu
        :default-active="activePath"
        :collapse="collapsed"
        :collapse-transition="false"
        router
        class="menu"
      >
        <el-menu-item-group v-for="group in menuGroups" :key="group.name" :title="group.name">
          <el-menu-item v-for="item in group.items" :key="item.path" :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <template #title>{{ item.title }}</template>
          </el-menu-item>
        </el-menu-item-group>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="header">
        <div class="header-left">
          <el-icon class="collapse-btn" @click="collapsed = !collapsed">
            <component :is="collapsed ? 'Expand' : 'Fold'" />
          </el-icon>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item v-for="item in breadcrumb" :key="item">{{ item }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>

        <div class="header-right">
          <el-tag size="small" type="info" effect="plain">{{ userStore.profile?.role_name }}</el-tag>
          <el-dropdown trigger="click">
            <span class="user-entry">
              {{ userStore.profile?.name }}
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>登录名：{{ userStore.profile?.username }}</el-dropdown-item>
                <el-dropdown-item disabled>园区：{{ userStore.profile?.campus ?? '未设置' }}</el-dropdown-item>
                <el-dropdown-item divided @click="handleLogout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main class="main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  height: 100%;
}

.aside {
  background: #0f1a2b;
  transition: width 0.2s ease;
  overflow: hidden;
}

.brand {
  height: var(--sd-header-h);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.brand-mark {
  width: 30px;
  height: 30px;
  flex: 0 0 30px;
  border-radius: 8px;
  background: var(--sd-primary);
  color: #fff;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
}

.brand-title {
  color: #eaf0fa;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.2;
}

.brand-sub {
  color: #7d8ca3;
  font-size: 11px;
  letter-spacing: 0.5px;
}

.menu {
  border-right: none;
  background: transparent;
  --el-menu-bg-color: transparent;
  --el-menu-text-color: #b9c4d4;
  --el-menu-hover-bg-color: rgba(255, 255, 255, 0.06);
  --el-menu-active-color: #ffffff;
}

.menu :deep(.el-menu-item-group__title) {
  color: #5f6d80;
  font-size: 11px;
  padding-left: 16px !important;
}

.menu :deep(.el-menu-item.is-active) {
  background: var(--sd-primary);
  border-radius: 6px;
  margin: 0 8px;
}

.header {
  height: var(--sd-header-h);
  background: var(--sd-panel);
  border-bottom: 1px solid var(--sd-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.collapse-btn {
  cursor: pointer;
  color: var(--sd-text-sub);
}

.header-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.user-entry {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  color: var(--sd-text);
}

.main {
  padding: 0;
  background: var(--sd-bg);
  overflow: hidden;
}
</style>
