<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()
const need = computed(() => (route.query.need as string) || '')
</script>

<template>
  <div class="page">
    <el-result icon="warning" title="403 没有操作权限" :sub-title="need ? `缺少权限码：${need}` : '当前角色无权访问该页面'">
      <template #extra>
        <el-button @click="router.back()">返回</el-button>
        <el-button type="primary" @click="router.push('/dashboard')">回到工作台</el-button>
      </template>
    </el-result>
    <p class="tip">
      权限由角色矩阵控制：请联系管理员在「系统管理 → 角色权限」中为该角色勾选对应权限，
      保存后需要重新登录才能生效。
    </p>
  </div>
</template>

<style scoped>
.page {
  padding: 48px 16px;
  text-align: center;
}

.tip {
  max-width: 560px;
  margin: 0 auto;
  color: var(--sd-text-sub);
  line-height: 1.8;
  font-size: 13px;
}
</style>
