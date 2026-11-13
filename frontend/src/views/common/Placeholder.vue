<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useUserStore } from '@/stores/user'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()

const title = computed(() => (route.meta.title as string) ?? '该页面')
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="placeholder">
      <el-empty :description="`${title}尚未开放`">
        <template #image>
          <el-icon :size="56" color="var(--sd-text-sub)"><Tools /></el-icon>
        </template>
        <p class="hint">
          本页属于阶段一后续批次（S4 起按业务模块交付）。当前批次已完成：登录认证、用户管理、
          角色权限矩阵、数据字典、操作日志。
        </p>
        <div class="actions">
          <el-button @click="router.back()">返回上一页</el-button>
          <el-button type="primary" @click="router.push('/dashboard')">回到工作台</el-button>
        </div>
      </el-empty>
    </el-card>

    <el-card v-if="userStore.profile" shadow="never" class="profile">
      <template #header>当前登录身份</template>
      <el-descriptions :column="3" size="small">
        <el-descriptions-item label="登录名">{{ userStore.profile.username }}</el-descriptions-item>
        <el-descriptions-item label="姓名">{{ userStore.profile.name }}</el-descriptions-item>
        <el-descriptions-item label="角色">{{ userStore.profile.role_name }}</el-descriptions-item>
        <el-descriptions-item label="园区">{{ userStore.profile.campus ?? '未设置' }}</el-descriptions-item>
        <el-descriptions-item label="权限码数量">{{ userStore.profile.perms.length }}</el-descriptions-item>
      </el-descriptions>
    </el-card>
  </div>
</template>

<style scoped>
.placeholder {
  border-radius: var(--sd-radius-lg);
}

.hint {
  max-width: 520px;
  color: var(--sd-text-sub);
  line-height: 1.8;
  margin: 0 0 16px;
}

.actions {
  display: flex;
  gap: 8px;
  justify-content: center;
}

.profile {
  margin-top: var(--sd-gap);
  border-radius: var(--sd-radius-lg);
}
</style>
