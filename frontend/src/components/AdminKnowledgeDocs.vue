<template>
  <div class="kb-docs">
    <div class="kb-header">
      <span class="title">知识库维护</span>
      <el-button size="small" :loading="loading" @click="loadDocuments">刷新</el-button>
    </div>

    <div v-if="documents.length === 0" class="kb-empty">
      暂无文档
    </div>

    <div v-else class="kb-list">
      <div v-for="doc in documents" :key="doc.document_id" class="kb-item">
        <div class="kb-main">
          <div class="kb-name" :title="doc.filename">{{ doc.filename }}</div>
          <div class="kb-meta">
            <el-tag size="small" effect="plain">{{ doc.status }}</el-tag>
            <span>{{ doc.chunk_count }} 块</span>
            <span v-if="doc.faculty">{{ doc.faculty }}</span>
            <span v-if="doc.programme">{{ doc.programme }}</span>
            <span>上传者: {{ doc.uploader || '-' }}</span>
          </div>
        </div>
        <div class="kb-actions">
          <el-button
            size="small"
            type="warning"
            plain
            :loading="rebuildingId === doc.document_id"
            @click="handleRebuild(doc)"
          >
            重建
          </el-button>
          <el-button
            size="small"
            type="danger"
            plain
            :loading="deletingId === doc.document_id"
            @click="handleDelete(doc)"
          >
            删除
          </el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  deleteAdminKnowledgeDocument,
  fetchAdminKnowledgeDocuments,
  rebuildAdminKnowledgeDocument,
} from '../api/index.js'

const documents = ref([])
const loading = ref(false)
const deletingId = ref('')
const rebuildingId = ref('')

async function loadDocuments() {
  loading.value = true
  try {
    const { documents: rows } = await fetchAdminKnowledgeDocuments()
    documents.value = Array.isArray(rows) ? rows : []
  } catch {
    ElMessage.error('加载知识库文档失败')
  } finally {
    loading.value = false
  }
}

async function handleDelete(doc) {
  try {
    await ElMessageBox.confirm(
      `确认删除文档「${doc.filename}」吗？删除后将无法被检索命中。`,
      '确认删除',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }

  deletingId.value = doc.document_id
  try {
    await deleteAdminKnowledgeDocument(doc.document_id)
    ElMessage.success('文档已删除')
    await loadDocuments()
  } catch {
    ElMessage.error('删除失败，请稍后重试')
  } finally {
    deletingId.value = ''
  }
}

async function handleRebuild(doc) {
  rebuildingId.value = doc.document_id
  try {
    await rebuildAdminKnowledgeDocument(doc.document_id)
    ElMessage.success('文档重建成功')
    await loadDocuments()
  } catch {
    ElMessage.error('重建失败，请检查后端日志')
  } finally {
    rebuildingId.value = ''
  }
}

onMounted(() => {
  loadDocuments()
})
</script>

<style scoped>
.kb-docs {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.kb-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.kb-empty {
  font-size: 12px;
  color: var(--text-secondary);
  padding: 8px 0;
}

.kb-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.kb-item {
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 10px;
  background: var(--bg-tertiary);
  display: flex;
  justify-content: space-between;
  gap: 10px;
}

.kb-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.kb-name {
  font-size: 13px;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 280px;
}

.kb-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--text-secondary);
}

.kb-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
</style>
