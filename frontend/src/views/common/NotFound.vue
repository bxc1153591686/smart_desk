<script setup lang="ts">
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <div class="page">
    <el-result icon="info" title="404 页面不存在" sub-title="链接可能已失效，或该页面在后续批次才开放">
      <template #extra>
        <el-button type="primary" @click="router.push('/dashboard')">回到工作台</el-button>
      </template>
    </el-result>
  </div>
</template>

<style scoped>
.page {
  padding: 48px 16px;
}
</style>
