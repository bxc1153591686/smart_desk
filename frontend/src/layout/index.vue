<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'

import { useUserStore } from '@/stores/user'
import { getSessionProfile, openIndependentLogin } from '@/utils/auth'

interface MenuItem {
  path: string
  title: string
  icon: string
  badge?: string
}

interface MenuGroup {
  name: string
  items: MenuItem[]
}

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const collapsed = ref(false)
const menuScroll = ref<HTMLElement | null>(null)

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
      badge: meta.badge as string | undefined,
    })
  }
  return groups
})

const activePath = computed(() => route.path)

/**
 * 菜单可滚动后，要保证当前页对应的项在视口里：从别处深链进"操作日志"时，
 * 该项在菜单底部，不滚过去用户看到的是一屏"没选中任何项"。
 */
watch(
  activePath,
  async () => {
    const menu = menuScroll.value
    if (!menu) return
    await nextTick()
    const active = menu.querySelector<HTMLElement>('.el-menu-item.is-active')
    active?.scrollIntoView({ block: 'nearest' })
  },
  { immediate: true },
)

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

/**
 * 多账号演示：一个浏览器标签页只持有一个登录态（localStorage 按 origin 共享），
 * 想同时看报单人和一线两个视角，就让每个标签页各自守着自己的登录位。
 * 默认登录位不显示任何额外标识，多开时才在右上角标出来，避免看着像多出来的权限标签。
 */
const sessionProfile = getSessionProfile()
</script>

<template>
  <el-container class="layout">
    <el-aside :width="collapsed ? 'var(--sd-aside-w-collapsed)' : 'var(--sd-aside-w)'" class="aside">
      <div class="brand">
        <div class="brand-mark">枢</div>
        <div v-show="!collapsed" class="brand-text">
          <div class="brand-title">智枢</div>
          <div class="brand-sub">SmartDesk</div>
        </div>
      </div>

      <div ref="menuScroll" class="menu-scroll">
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
              <template #title>
                <span class="menu-label">
                  {{ item.title }}
                  <span v-if="item.badge" class="role-badge">{{ item.badge }}</span>
                </span>
              </template>
            </el-menu-item>
          </el-menu-item-group>
        </el-menu>
      </div>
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
          <el-tag v-if="sessionProfile" size="small" effect="plain" class="profile-tag">
            登录位 {{ sessionProfile.toUpperCase() }}
          </el-tag>
          <el-tag size="small" type="info" effect="plain">{{ userStore.profile?.role_name }}</el-tag>
          <el-tag
            v-if="userStore.profile?.expert_group"
            size="small"
            type="success"
            effect="plain"
          >
            {{ userStore.profile.expert_group_name ?? userStore.profile.expert_group }}
          </el-tag>
          <el-dropdown trigger="click">
            <span class="user-entry">
              {{ userStore.profile?.name }}
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>登录名：{{ userStore.profile?.username }}</el-dropdown-item>
                <el-dropdown-item v-if="userStore.profile?.expert_group" disabled>
                  负责类别：{{ userStore.profile.expert_group_name ?? userStore.profile.expert_group }}
                </el-dropdown-item>
                <el-dropdown-item disabled>园区：{{ userStore.profile?.campus ?? '未设置' }}</el-dropdown-item>
                <el-dropdown-item disabled>
                  登录位：{{ sessionProfile ? sessionProfile.toUpperCase() : '默认' }}
                </el-dropdown-item>
                <el-dropdown-item divided @click="openIndependentLogin">
                  新开独立登录位（多账号演示）
                </el-dropdown-item>
                <el-dropdown-item @click="handleLogout">退出登录</el-dropdown-item>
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
  display: flex;
  flex-direction: column;
  /* 宽度动画时裁掉溢出，但纵向滚动交给 .menu-scroll —— 1366×768 上 10 个菜单项 + 5 个分组标题
     会超过可视高度，若这里 overflow:hidden 且菜单不可滚，最后一组（系统管理）直接被裁掉，
     表现为"明明有权限却找不到页面"。 */
  overflow: hidden;
}

.brand {
  height: var(--sd-header-h);
  flex: 0 0 auto;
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

.menu-scroll {
  flex: 1 1 auto;
  /* flex 子项默认 min-height:auto，不显式设 0 的话内容多高就撑多高，滚动条永不出现 */
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding-bottom: 12px;
}

.menu-scroll::-webkit-scrollbar {
  width: 6px;
}

.menu-scroll::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.16);
  border-radius: 3px;
}

.menu-scroll::-webkit-scrollbar-thumb:hover {
  background: rgba(255, 255, 255, 0.28);
}

.menu-scroll::-webkit-scrollbar-track {
  background: transparent;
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

/* 菜单标题 + 岗位标签：标签刻意做低调（小字号、半透明描边），
   只提示"这个台给谁用"，不跟主标题抢视觉。收起侧栏时随 #title 一起隐藏。 */
.menu-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}

.role-badge {
  font-size: 10px;
  line-height: 1;
  padding: 2px 5px;
  border-radius: 3px;
  color: #7d8ca3;
  border: 1px solid rgba(125, 140, 163, 0.35);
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

/* 多开演示时的登录位标识：只在非默认位出现，低调到不影响正常截图 */
.profile-tag {
  color: var(--sd-primary);
  border-color: var(--sd-primary);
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
