import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

import Layout from '@/layout/index.vue'
import { useUserStore } from '@/stores/user'

/**
 * 菜单由路由表生成（见 layout/index.vue）：meta.group 分组、meta.permission 过滤、
 * meta.hidden 不进菜单。这样加页面只改这里一处，不会出现"有页面没入口"。
 */
const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/login/index.vue'),
    meta: { title: '登录', hidden: true },
  },
  {
    path: '/',
    component: Layout,
    redirect: '/dashboard',
    children: [
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/dashboard/index.vue'),
        meta: { title: '工作台', icon: 'Odometer', group: '概览' },
      },
      {
        path: 'ticket/confirm',
        name: 'ticket-confirm',
        component: () => import('@/views/ticket/confirm/index.vue'),
        meta: { title: '报修验收台', icon: 'Tickets', group: '业务', permission: 'ticket:confirm', badge: '报修员' },
      },
      {
        path: 'ticket/dispatch',
        name: 'ticket-dispatch',
        component: () => import('@/views/ticket/dispatch/index.vue'),
        meta: { title: '工单分派台', icon: 'Promotion', group: '业务', permission: 'ticket:assign', badge: '一线' },
      },
      {
        path: 'ticket/review',
        name: 'ticket-review',
        component: () => import('@/views/ticket/review/index.vue'),
        meta: { title: '专家工作台', icon: 'CircleCheck', group: '业务', permission: 'ticket:review', badge: '二线' },
      },
      {
        path: 'ticket/faq',
        name: 'ticket-faq',
        component: () => import('@/views/ticket/faq/index.vue'),
        meta: { title: '常见问题库与候选', icon: 'Notebook', group: '业务', permission: 'faq:confirm' },
      },
      {
        path: 'knowledge/chat',
        name: 'kb-chat',
        component: () => import('@/views/knowledge/chat/index.vue'),
        meta: { title: '知识问答', icon: 'ChatDotRound', group: '知识问答', permission: 'kb:chat' },
      },
      {
        path: 'knowledge/docs',
        name: 'kb-docs',
        component: () => import('@/views/knowledge/docs/index.vue'),
        meta: { title: '知识库管理', icon: 'Files', group: '知识问答', permission: 'kb:manage' },
      },
      {
        path: 'knowledge/eval',
        name: 'kb-eval',
        component: () => import('@/views/knowledge/eval/index.vue'),
        meta: { title: '问答评估', icon: 'DataAnalysis', group: '知识问答', permission: 'eval:run' },
      },
      {
        path: 'agent/models',
        name: 'agent-models',
        component: () => import('@/views/agent/models/index.vue'),
        meta: { title: '模型服务', icon: 'Cpu', group: '智能体平台', permission: 'model:manage' },
      },
      {
        path: 'agent/orchestration',
        name: 'agent-orchestration',
        component: () => import('@/views/agent/orchestration/index.vue'),
        meta: { title: '智能体编排', icon: 'Share', group: '智能体平台', permission: 'agent:manage' },
      },
      {
        path: 'agent/console',
        name: 'agent-console',
        component: () => import('@/views/agent/console/index.vue'),
        meta: { title: '运行台', icon: 'Monitor', group: '智能体平台', permission: 'agent:run' },
      },
      {
        path: 'system/user',
        name: 'system-user',
        component: () => import('@/views/system/user/index.vue'),
        meta: { title: '用户管理', icon: 'User', group: '系统管理', permission: 'system:user' },
      },
      {
        path: 'system/role',
        name: 'system-role',
        component: () => import('@/views/system/role/index.vue'),
        meta: { title: '角色权限', icon: 'Lock', group: '系统管理', permission: 'system:role' },
      },
      {
        path: 'system/dict',
        name: 'system-dict',
        component: () => import('@/views/system/dict/index.vue'),
        meta: { title: '数据字典', icon: 'Collection', group: '系统管理', permission: 'system:dict' },
      },
      {
        path: 'system/log',
        name: 'system-log',
        component: () => import('@/views/system/log/index.vue'),
        meta: { title: '操作日志', icon: 'Tickets', group: '系统管理', permission: 'system:log' },
      },
    ],
  },
  {
    path: '/403',
    name: 'forbidden',
    component: () => import('@/views/common/Forbidden.vue'),
    meta: { title: '无权限', hidden: true },
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/common/NotFound.vue'),
    meta: { title: '页面不存在', hidden: true },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async (to) => {
  const userStore = useUserStore()

  if (to.name === 'login') {
    // 已登录还去登录页：直接回首页，避免"登录成功后又看到登录框"
    return userStore.isLoggedIn ? { path: '/' } : true
  }

  if (!userStore.isLoggedIn) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  if (!userStore.profile) {
    try {
      await userStore.fetchProfile()
    } catch {
      // token 无效/账号停用：清掉本地态再回登录页，否则会卡在空白布局
      userStore.logout()
      return { name: 'login', query: { redirect: to.fullPath } }
    }
  }

  const required = to.meta.permission as string | undefined
  if (required && !userStore.hasPerm(required)) {
    return { name: 'forbidden', query: { from: to.fullPath, need: required } }
  }
  return true
})

router.afterEach((to) => {
  const title = to.meta.title as string | undefined
  document.title = title ? `${title} · 智枢 SmartDesk` : '智枢 SmartDesk'
})

export default router
