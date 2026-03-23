<template>
  <div class="file-upload">
    <!-- 上传区域 -->
    <el-upload
      ref="uploadRef"
      class="upload-area"
      drag
      action=""
      :auto-upload="false"
      :on-change="handleFileChange"
      :show-file-list="false"
      accept=".pdf"
      :disabled="uploading"
    >
      <div class="upload-icon">
        <el-icon :size="32"><UploadFilled /></el-icon>
      </div>
      <div class="upload-text">拖拽文件到此处，或 <em>点击上传</em></div>
      <div class="upload-tip">支持 PDF 格式</div>
    </el-upload>

    <!-- 标签预设（可选） -->
    <div class="tag-presets">
      <el-input
        v-model="presetFaculty"
        placeholder="学院 Faculty（可选，留空自动识别）"
        size="small"
        clearable
      />
      <el-input
        v-model="presetProgramme"
        placeholder="专业 Programme（可选，留空自动识别）"
        size="small"
        clearable
      />
    </div>

    <!-- 文件列表 -->
    <div class="file-list" v-if="fileList.length > 0">
      <div
        v-for="(file, index) in fileList"
        :key="index"
        class="file-item"
        :class="file.status"
      >
        <div class="file-info">
          <el-icon class="file-icon"><Document /></el-icon>
          <div class="file-detail">
            <div class="file-name" :title="file.name">{{ file.name }}</div>
            <div class="file-size">{{ formatSize(file.size) }}</div>
          </div>
        </div>

        <div class="file-actions">
          <!-- 状态显示 -->
          <el-tag
            v-if="file.status === 'success'"
            type="success"
            size="small"
            effect="dark"
            round
          >
            <el-icon><Check /></el-icon>
            {{ file.chunkCount }} 块
          </el-tag>

          <el-tag
            v-else-if="file.status === 'error'"
            type="danger"
            size="small"
            effect="dark"
            round
          >
            失败
          </el-tag>

          <el-progress
            v-else-if="file.status === 'uploading'"
            type="circle"
            :percentage="file.progress"
            :width="28"
            :stroke-width="3"
          />

          <!-- 上传/删除按钮 -->
          <el-button
            v-if="file.status === 'pending'"
            type="primary"
            size="small"
            :icon="Upload"
            :loading="file.status === 'uploading'"
            @click="handleUpload(index)"
            circle
          />

          <el-button
            v-if="file.status !== 'uploading'"
            type="danger"
            size="small"
            :icon="Delete"
            @click="handleRemove(index)"
            circle
            plain
          />
        </div>
      </div>
    </div>

    <!-- 批量操作 -->
    <div class="batch-actions" v-if="pendingCount > 0">
      <el-button
        type="primary"
        size="small"
        :loading="uploading"
        @click="handleUploadAll"
      >
        <el-icon><Upload /></el-icon>
        全部上传 ({{ pendingCount }})
      </el-button>
      <el-button
        size="small"
        @click="handleClearAll"
        :disabled="uploading"
      >
        清空列表
      </el-button>
    </div>

    <!-- 统计信息 -->
    <div class="upload-stats" v-if="successCount > 0">
      <el-icon color="#3fb950"><CircleCheck /></el-icon>
      <span>已入库 {{ successCount }} 个文件，共 {{ totalChunks }} 个文档块</span>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { Upload, Delete } from '@element-plus/icons-vue'
import { uploadDocument } from '../api/index.js'
import { ElMessage } from 'element-plus'

const uploadRef = ref(null)
const uploading = ref(false)
const presetFaculty = ref('')
const presetProgramme = ref('')

const fileList = ref([])

const pendingCount = computed(
  () => fileList.value.filter((f) => f.status === 'pending').length
)
const successCount = computed(
  () => fileList.value.filter((f) => f.status === 'success').length
)
const totalChunks = computed(
  () => fileList.value.reduce((sum, f) => sum + (f.chunkCount || 0), 0)
)

function formatSize(bytes) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
}

function handleFileChange(uploadFile) {
  const raw = uploadFile.raw

  // 校验文件类型
  if (!raw.name.toLowerCase().endsWith('.pdf')) {
    ElMessage.warning('目前仅支持 PDF 格式文件')
    return
  }

  // 校验文件大小 (50MB)
  if (raw.size > 50 * 1024 * 1024) {
    ElMessage.warning('文件大小不能超过 50MB')
    return
  }

  // 检查是否已添加
  if (fileList.value.some((f) => f.name === raw.name && f.size === raw.size)) {
    ElMessage.info('该文件已在列表中')
    return
  }

  fileList.value.push({
    name: raw.name,
    size: raw.size,
    raw: raw,
    status: 'pending', // pending | uploading | success | error
    progress: 0,
    chunkCount: 0,
    error: '',
  })
}

async function handleUpload(index) {
  const file = fileList.value[index]
  if (!file || file.status === 'uploading') return

  file.status = 'uploading'
  file.progress = 0
  uploading.value = true

  try {
    const result = await uploadDocument(file.raw, (percent) => {
      file.progress = percent
    }, { faculty: presetFaculty.value, programme: presetProgramme.value })

    file.status = 'success'
    file.chunkCount = result.chunk_count
    ElMessage.success(`"${file.name}" 已成功入库（${result.chunk_count} 个文档块）`)
  } catch (err) {
    console.error('上传失败:', err)
    file.status = 'error'
    file.error = err.response?.data?.error || '上传失败'
    ElMessage.error(`"${file.name}" 上传失败: ${file.error}`)
  } finally {
    uploading.value = false
  }
}

async function handleUploadAll() {
  for (let i = 0; i < fileList.value.length; i++) {
    if (fileList.value[i].status === 'pending') {
      await handleUpload(i)
    }
  }
}

function handleRemove(index) {
  fileList.value.splice(index, 1)
}

function handleClearAll() {
  fileList.value = fileList.value.filter((f) => f.status === 'uploading')
}
</script>

<style scoped>
.file-upload {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

/* ---- 拖拽上传区 ---- */
.upload-area {
  width: 100%;
}

.upload-area :deep(.el-upload) {
  width: 100%;
}

.upload-area :deep(.el-upload-dragger) {
  width: 100%;
  padding: 20px;
  border-radius: 10px;
  transition: all 0.3s;
}

.upload-icon {
  color: var(--accent-color);
  margin-bottom: 8px;
}

.upload-text {
  font-size: 13px;
  color: var(--text-primary);
}

.upload-text em {
  color: var(--accent-color);
  font-style: normal;
}

.upload-tip {
  font-size: 12px;
  color: var(--text-secondary);
  margin-top: 4px;
}

/* ---- 标签预设 ---- */
.tag-presets {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* ---- 文件列表 ---- */
.file-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.file-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  background: var(--bg-tertiary);
  border-radius: 8px;
  border: 1px solid var(--border-color);
  transition: border-color 0.2s;
}

.file-item.success {
  border-color: var(--success-color);
}

.file-item.error {
  border-color: var(--danger-color);
}

.file-info {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1;
}

.file-icon {
  font-size: 20px;
  color: var(--accent-color);
  flex-shrink: 0;
}

.file-detail {
  min-width: 0;
}

.file-name {
  font-size: 13px;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 160px;
}

.file-size {
  font-size: 11px;
  color: var(--text-secondary);
}

.file-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

/* ---- 批量操作 ---- */
.batch-actions {
  display: flex;
  gap: 8px;
}

/* ---- 统计信息 ---- */
.upload-stats {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--success-color);
  padding: 8px 12px;
  background: rgba(63, 185, 80, 0.1);
  border-radius: 8px;
}
</style>
