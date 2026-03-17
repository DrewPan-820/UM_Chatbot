<template>
  <div class="admin-jobs">
    <div class="jobs-header">
      <span>画像解析任务（最近 100 条）</span>
      <el-button text size="small" :loading="loading" @click="loadJobs">刷新</el-button>
    </div>

    <div v-if="jobs.length === 0" class="empty-tip">暂无解析任务</div>

    <div v-else class="job-list">
      <div v-for="job in jobs" :key="job.job_id" class="job-item">
        <div class="job-main">
          <div class="job-title">{{ job.username }} · {{ job.original_filename }}</div>
          <div class="job-meta">
            <el-tag size="small" effect="plain">{{ job.status }}</el-tag>
            <el-tag size="small" effect="plain" type="info">{{ job.method }}</el-tag>
            <el-tag
              size="small"
              effect="plain"
              :type="job.confidence >= 0.8 ? 'success' : job.confidence >= 0.6 ? 'warning' : 'danger'"
            >
              置信度 {{ Math.round((job.confidence || 0) * 100) }}%
            </el-tag>
          </div>
          <div v-if="job.missing_fields?.length" class="missing-fields">
            缺失：{{ job.missing_fields.join('、') }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { fetchAdminProfileJobs } from '../api/index.js'

const loading = ref(false)
const jobs = ref([])

async function loadJobs() {
  loading.value = true
  try {
    const res = await fetchAdminProfileJobs()
    jobs.value = res.jobs || []
  } catch (err) {
    ElMessage.error(err?.response?.data?.error || '获取任务列表失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadJobs()
})
</script>

<style scoped>
.admin-jobs {
  margin-top: 12px;
  border: 1px solid var(--border-color);
  border-radius: 10px;
  padding: 10px;
  background: var(--bg-tertiary);
}

.jobs-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 8px;
}

.empty-tip {
  font-size: 12px;
  color: var(--text-secondary);
}

.job-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 260px;
  overflow-y: auto;
}

.job-item {
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 8px;
  background: var(--bg-secondary);
}

.job-title {
  font-size: 12px;
  color: var(--text-primary);
  margin-bottom: 6px;
}

.job-meta {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.missing-fields {
  margin-top: 6px;
  font-size: 12px;
  color: var(--warning-color, #e6a23c);
}
</style>
