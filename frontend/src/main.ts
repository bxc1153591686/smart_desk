import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import 'element-plus/dist/index.css'
import '@/styles/tokens.css'

import App from './App.vue'
import router from './router'
import { setTokenRefreshedHandler, setUnauthorizedHandler } from '@/api/request'
import { useUserStore } from '@/stores/user'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn })

// 图标全量注册：菜单是按 meta.icon 的字符串动态渲染的，按需引入拿不到组件
for (const [name, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(name, component)
}

// 401 的跳转动作在入口注入：request.ts 不直接依赖 router，避免循环引用
setUnauthorizedHandler(() => {
  const current = router.currentRoute.value
  if (current.name === 'login') return
  router.replace({ name: 'login', query: { redirect: current.fullPath } })
})

// 无感刷新换了 token，权限码快照也在里面，重取一次 profile 让菜单与按钮同步
setTokenRefreshedHandler(() => {
  void useUserStore().fetchProfile()
})

app.mount('#app')
