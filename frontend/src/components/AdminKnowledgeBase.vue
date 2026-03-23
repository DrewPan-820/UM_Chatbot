<template>
  <div class="kb-page">
    <!-- 顶部操作栏 -->
    <div class="kb-toolbar">
      <h3>知识库管理</h3>
      <div class="toolbar-actions">
        <el-button type="primary" :icon="Upload" @click="showUploadDialog = true">
          上传文档
        </el-button>
        <el-button :icon="Refresh" :loading="loading" @click="loadDocuments">
          刷新
        </el-button>
      </div>
    </div>

    <!-- 统计卡片 -->
    <div class="kb-stats">
      <div class="stat-card">
        <div class="stat-value">{{ documents.length }}</div>
        <div class="stat-label">文档总数</div>
      </div>
      <div class="stat-card">
        <div class="stat-value">{{ activeCount }}</div>
        <div class="stat-label">已生效</div>
      </div>
      <div class="stat-card">
        <div class="stat-value">{{ totalChunks }}</div>
        <div class="stat-label">总分块数</div>
      </div>
      <div class="stat-card">
        <div class="stat-value">{{ facultyCount }}</div>
        <div class="stat-label">覆盖学院</div>
      </div>
    </div>

    <!-- 文档表格 -->
    <div class="kb-table-wrap">
      <el-table
        :data="documents"
        stripe
        :header-cell-style="{ background: 'var(--bg-tertiary)', color: 'var(--text-primary)' }"
        :cell-style="{ color: 'var(--text-primary)', background: 'var(--bg-secondary)' }"
        empty-text="暂无知识库文档"
        style="width: 100%"
      >
        <el-table-column prop="filename" label="文件名" min-width="200" show-overflow-tooltip />
        <el-table-column prop="faculty" label="学院" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <span>{{ row.faculty || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="programme" label="专业" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <span>{{ row.programme || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="chunk_count" label="分块" width="80" align="center" />
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag
              :type="row.status === 'active' ? 'success' : 'info'"
              size="small"
              effect="dark"
              round
            >
              {{ row.status === 'active' ? '生效' : '已删除' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="uploader" label="上传者" width="100" align="center">
          <template #default="{ row }">
            <span>{{ row.uploader || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" align="center" fixed="right">
          <template #default="{ row }">
            <el-button
              text
              type="warning"
              size="small"
              :loading="rebuildingId === row.document_id"
              @click="handleRebuild(row)"
            >
              重建
            </el-button>
            <el-button
              text
              type="danger"
              size="small"
              :loading="deletingId === row.document_id"
              @click="handleDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 上传弹窗 -->
    <el-dialog
      v-model="showUploadDialog"
      title="上传知识库文档"
      width="520px"
      :close-on-click-modal="false"
      class="upload-dialog"
    >
      <div class="upload-form">
        <div class="form-row">
          <label>学院 Faculty（可选，留空自动识别）</label>
          <el-input v-model="uploadFaculty" placeholder="例如 Faculty of Computer Science & IT" clearable />
        </div>
        <div class="form-row">
          <label>专业 Programme（可选，留空自动识别）</label>
          <el-input v-model="uploadProgramme" placeholder="例如 Master of Data Science" clearable />
        </div>
        <div class="form-row">
          <label>选择文件</label>
          <el-upload
            ref="uploadRef"
            drag
            action=""
            :auto-upload="false"
            :on-change="handleFileChange"
            :show-file-list="false"
            accept=".pdf"
            :disabled="uploading"
          >
            <div class="upload-drag-area">
              <el-icon :size="36"><UploadFilled /></el-icon>
              <div class="upload-drag-text">拖拽 PDF 到此处，或 <em>点击选择</em></div>
            </div>
          </el-upload>
        </div>

        <!-- 已选文件列表 -->
        <div class="selected-files" v-if="fileList.length > 0">
          <div
            v-for="(file, idx) in fileList"
            :key="idx"
            class="selected-file"
            :class="file.status"
          >
            <div class="file-info">
              <el-icon><Document /></el-icon>
              <span class="file-name">{{ file.name }}</span>
              <span class="file-size">{{ formatSize(file.size) }}</span>
            </div>
            <div class="file-status">
              <el-tag v-if="file.status === 'success'" type="success" size="small" effect="dark" round>
                {{ file.chunkCount }} 块
              </el-tag>
              <el-tag v-else-if="file.status === 'error'" type="danger" size="small" effect="dark" round>
                失败
              </el-tag>
              <el-progress
                v-else-if="file.status === 'uploading'"
                type="circle"
                :percentage="file.progress"
                :width="28"
                :stroke-width="3"
              />
              <el-button
                v-if="file.status !== 'uploading'"
                :icon="Delete"
                type="danger"
                size="small"
                circle
                plain
                @click="fileList.splice(idx, 1)"
              />
            </div>
          </div>
        </div>
      </div>

      <template #footer>
        <el-button @click="showUploadDialog = false" :disabled="uploading">取消</el-button>
        <el-button
          type="primary"
          :loading="uploading"
          :disabled="pendingFiles.length === 0"
          @click="handleUploadAll"
        >
          上传 ({{ pendingFiles.length }})
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { Upload, Refresh, Delete } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  uploadDocument,
  fetchAdminKnowledgeDocuments,
  deleteAdminKnowledgeDocument,
  rebuildAdminKnowledgeDocument,
} from '../api/index.js'

const documents = ref([])
const loading = ref(false)
const deletingId = ref('')
const rebuildingId = ref('')
const showUploadDialog = ref(false)
const uploading = ref(false)
const uploadFaculty = ref('')
const uploadProgramme = ref('')
const fileList = ref([])

const activeCount = computed(() => documents.value.filter(d => d.status === 'active').length)
const totalChunks = computed(() => documents.value.reduce((s, d) => s + (d.chunk_count || 0), 0))
const facultyCount = computed(() => {
  const faculties = new Set(documents.value.map(d => d.faculty).filter(Boolean))
  return faculties.size
})
const pendingFiles = computed(() => fileList.value.filter(f => f.status === 'pending'))

function formatSize(bytes) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
}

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

function handleFileChange(uploadFile) {
  const raw = uploadFile.raw
  if (!raw.name.toLowerCase().endsWith('.pdf')) {
    ElMessage.warning('目前仅支持 PDF 格式文件')
    return
  }
  if (raw.size > 50 * 1024 * 1024) {
    ElMessage.warning('文件大小不能超过 50MB')
    return
  }
  if (fileList.value.some(f => f.name === raw.name && f.size === raw.size)) {
    ElMessage.info('该文件已在列表中')
    return
  }
  fileList.value.push({
    name: raw.name,
    size: raw.size,
    raw,
    status: 'pending',
    progress: 0,
    chunkCount: 0,
  })
}

async function handleUploadAll() {
  uploading.value = true
  for (const file of fileList.value) {
    if (file.status !== 'pending') continue
    file.status = 'uploading'
    file.progress = 0
    try {
      const result = await uploadDocument(
        file.raw,
        (pct) => { file.progress = pct },
        { faculty: uploadFaculty.value, programme: uploadProgramme.value },
      )
      file.status = 'success'
      file.chunkCount = result.chunk_count
      ElMessage.success(`"${file.name}" 入库成功（${result.chunk_count} 块）`)
    } catch (err) {
      file.status = 'error'
      ElMessage.error(`"${file.name}" 上传失败: ${err.response?.data?.error || '未知错误'}`)
    }
  }
  uploading.value = false
  await loadDocuments()
}

async function handleDelete(doc) {
  try {
    await ElMessageBox.confirm(
      `确认删除文档「${doc.filename}」吗？删除后将无法被检索。`,
      '确认删除',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch { return }

  deletingId.value = doc.document_id
  try {
    await deleteAdminKnowledgeDocument(doc.document_id)
    ElMessage.success('文档已删除')
    await loadDocuments()
  } catch {
    ElMessage.error('删除失败')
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
    ElMessage.error('重建失败')
  } finally {
    rebuildingId.value = ''
  }
}

onMounted(() => { loadDocuments() })
</script>

<style scoped>
.kb-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 24px 32px;
  height: 100%;
  overflow-y: auto;
}

/* ---- 顶部栏 ---- */
.kb-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.kb-toolbar h3 {
  font-size: 18px;
  font-weight: 600;
  color: var(--text-primary);
}

.toolbar-actions {
  display: flex;
  gap: 8px;
}

/* ---- 统计卡片 ---- */
.kb-stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
}

.stat-card {
  background: var(--bg-tertiary);
  border: 1px solid var(--border-color);
  border-radius: 12px;
  padding: 18px 20px;
  text-align: center;
}

.stat-value {
  font-size: 28px;
  font-weight: 700;
  color: var(--accent-color);
  line-height: 1.2;
}

.stat-label {
  font-size: 13px;
  color: var(--text-secondary);
  margin-top: 4px;
}

/* ---- 表格 ---- */
.kb-table-wrap {
  border: 1px solid var(--border-color);
  border-radius: 12px;
  overflow: hidden;
  background: var(--bg-secondary);
}

.kb-table-wrap :deep(.el-table) {
  --el-table-bg-color: var(--bg-secondary);
  --el-table-tr-bg-color: var(--bg-secondary);
  --el-table-header-bg-color: var(--bg-tertiary);
  --el-table-row-hover-bg-color: var(--bg-tertiary);
  --el-table-border-color: var(--border-color);
  --el-table-text-color: var(--text-primary);
  --el-table-header-text-color: var(--text-secondary);
  color: var(--text-primary);
}

.kb-table-wrap :deep(.el-table__empty-text) {
  color: var(--text-secondary);
}

/* ---- 上传弹窗 ---- */
.upload-dialog :deep(.el-dialog) {
  background: var(--bg-secondary) !important;
  border: 1px solid var(--border-color);
  border-radius: 16px;
}

.upload-dialog :deep(.el-dialog__title) {
  color: var(--text-primary);
}

.upload-dialog :deep(.el-dialog__body) {
  padding-top: 12px;
}

.upload-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.form-row label {
  display: block;
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.upload-drag-area {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 24px;
  color: var(--text-secondary);
}

.upload-drag-text {
  font-size: 14px;
}

.upload-drag-text em {
  color: var(--accent-color);
  font-style: normal;
  cursor: pointer;
}

/* ---- 已选文件 ---- */
.selected-files {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.selected-file {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  background: var(--bg-tertiary);
  border: 1px solid var(--border-color);
  border-radius: 8px;
}

.selected-file.success { border-color: var(--success-color); }
.selected-file.error { border-color: var(--danger-color); }

.file-info {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.file-name {
  font-size: 13px;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 240px;
}

.file-size {
  font-size: 12px;
  color: var(--text-secondary);
  flex-shrink: 0;
}

.file-status {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
</style>
