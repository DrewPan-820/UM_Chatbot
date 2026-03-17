<template>
  <div class="profile-upload">
    <el-upload
      class="upload-area"
      drag
      action=""
      :auto-upload="false"
      :show-file-list="false"
      :on-change="handleFileChange"
      :disabled="uploading"
      accept=".pdf,.doc,.docx,.png,.jpg,.jpeg"
    >
      <div class="upload-icon">
        <el-icon :size="30"><UploadFilled /></el-icon>
      </div>
      <div class="upload-text">上传你的简历/成绩单，用于构建个人画像</div>
      <div class="upload-tip">支持 PDF / DOC / DOCX / PNG / JPG</div>
    </el-upload>

    <div v-if="currentFile" class="file-item">
      <div class="file-name">{{ currentFile.name }}</div>
      <div class="file-actions">
        <el-progress
          v-if="uploading"
          type="circle"
          :percentage="progress"
          :width="28"
          :stroke-width="3"
        />
        <el-button
          v-else
          type="primary"
          size="small"
          :icon="Upload"
          @click="handleUpload"
        >
          上传
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="statusTitle"
      :type="statusType"
      show-icon
      :closable="false"
      class="uploaded-alert"
      :title="statusTitle"
      :description="statusDescription"
    />

    <div v-if="draftProfile" class="action-row">
      <el-button size="small" @click="handleReparse" :loading="uploading" :disabled="uploading">
        重新解析
      </el-button>
      <el-button size="small" @click="showProfileEditor = true" :disabled="uploading">
        编辑画像
      </el-button>
      <el-button type="primary" size="small" @click="$emit('focus-chat')">
        开始咨询
      </el-button>
    </div>

    <el-dialog
      v-model="showProfileEditor"
      title="编辑画像（支持多段学历 / 多段工作）"
      width="860px"
      destroy-on-close
    >
      <template #header>
        <div class="card-header">
          <span>编辑画像（支持多段学历 / 多段工作）</span>
          <div style="display: flex; gap: 6px">
            <el-tag v-if="extractMethod" size="small" effect="plain">{{ extractMethod }}</el-tag>
            <el-tag v-if="extractConfidence > 0" size="small" effect="plain" :type="extractConfidence >= 0.8 ? 'success' : 'warning'">
              置信度 {{ Math.round(extractConfidence * 100) }}%
            </el-tag>
          </div>
        </div>
      </template>

      <div v-if="draftProfile">
        <el-form label-position="top" :model="draftProfile" class="profile-form">
          <el-form-item label="姓名"><el-input v-model="draftProfile.full_name" /></el-form-item>
          <el-form-item label="邮箱"><el-input v-model="draftProfile.email" /></el-form-item>
          <el-form-item label="手机号"><el-input v-model="draftProfile.phone" /></el-form-item>
          <el-form-item label="当前学历层级"><el-input v-model="draftProfile.current_degree_level" /></el-form-item>
          <el-form-item label="毕业院校"><el-input v-model="draftProfile.school" /></el-form-item>
          <el-form-item label="专业"><el-input v-model="draftProfile.major" /></el-form-item>
          <el-form-item label="毕业年份"><el-input v-model="draftProfile.graduation_year" /></el-form-item>
          <el-form-item label="GPA"><el-input v-model="draftProfile.gpa" /></el-form-item>
          <el-form-item label="GPA 制"><el-input v-model="draftProfile.gpa_scale" /></el-form-item>
        </el-form>

        <div class="section-title">教育经历（可多段）</div>
        <div
          v-for="(edu, idx) in draftProfile.education_history"
          :key="`edu-${idx}`"
          class="list-item"
        >
          <el-input v-model="edu.degree_level" placeholder="学历层级" />
          <el-input v-model="edu.school" placeholder="学校" />
          <el-input v-model="edu.major" placeholder="专业" />
          <el-input v-model="edu.start_year" placeholder="开始年份" />
          <el-input v-model="edu.end_year" placeholder="结束年份" />
          <el-button type="danger" text @click="removeEducation(idx)">删除</el-button>
        </div>
        <el-button size="small" @click="addEducation">+ 添加教育经历</el-button>

        <div class="section-title">工作经历（可多段）</div>
        <div
          v-for="(work, idx) in draftProfile.work_experience"
          :key="`work-${idx}`"
          class="list-item"
        >
          <el-input v-model="work.company" placeholder="公司" />
          <el-input v-model="work.role" placeholder="岗位" />
          <el-input v-model="work.start_date" placeholder="开始时间" />
          <el-input v-model="work.end_date" placeholder="结束时间" />
          <el-input v-model="work.summary" placeholder="经历摘要" />
          <el-button type="danger" text @click="removeWork(idx)">删除</el-button>
        </div>
        <el-button size="small" @click="addWork">+ 添加工作经历</el-button>

        <div class="section-title">语言成绩（可多条）</div>
        <div
          v-for="(test, idx) in draftProfile.language_tests"
          :key="`test-${idx}`"
          class="list-item"
        >
          <el-input v-model="test.test_type" placeholder="考试类型（IELTS/TOEFL...）" />
          <el-input v-model="test.score" placeholder="分数" />
          <el-input v-model="test.test_date" placeholder="考试日期" />
          <el-button type="danger" text @click="removeLanguageTest(idx)">删除</el-button>
        </div>
        <el-button size="small" @click="addLanguageTest">+ 添加语言成绩</el-button>
      </div>

      <template #footer>
        <div class="confirm-actions">
          <el-button @click="showProfileEditor = false">取消</el-button>
          <el-button
            type="primary"
            :loading="confirming"
            @click="handleSaveProfile"
          >
            保存画像
          </el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { Upload } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  fetchMyProfileJobs,
  fetchUserProfile,
  parseUserProfile,
  updateUserProfile,
  uploadUserProfileFile,
} from '../api/index.js'

const emit = defineEmits(['suggested-questions', 'focus-chat'])

const currentFile = ref(null)
const progress = ref(0)
const uploading = ref(false)
const lastUploadedFilename = ref('')
const lastJobId = ref('')
const draftProfile = ref(null)
const missingFields = ref([])
const confirming = ref(false)
const extractMethod = ref('')
const extractConfidence = ref(0)
const fieldConfidence = ref({})
const followUpQuestions = ref([])
const autoSaved = ref(false)
const showProfileEditor = ref(false)
const lowConfidenceFields = computed(() => {
  return Object.entries(fieldConfidence.value || {})
    .filter(([, v]) => Number(v) < 0.7)
    .map(([k]) => k)
})
const statusTitle = computed(() => {
  if (!draftProfile.value) return ''
  if (lastUploadedFilename.value) return `已上传：${lastUploadedFilename.value}`
  if (autoSaved.value) return '画像已自动填充并保存'
  return ''
})
const statusDescription = computed(() => {
  if (!draftProfile.value) return ''
  if (missingFields.value.length || lowConfidenceFields.value.length) {
    return '系统已自动保存画像。缺失/低置信字段可在“编辑画像”中按需补充。'
  }
  return '系统已自动保存画像，你可以直接进入聊天咨询。'
})
const statusType = computed(() => {
  if (missingFields.value.length || lowConfidenceFields.value.length) return 'warning'
  return 'success'
})

function ensureProfileShape(profile) {
  if (!profile || typeof profile !== 'object') return
  if (!Array.isArray(profile.education_history)) profile.education_history = []
  if (!Array.isArray(profile.work_experience)) profile.work_experience = []
  if (!Array.isArray(profile.language_tests)) profile.language_tests = []
}

function handleFileChange(uploadFile) {
  const raw = uploadFile.raw
  if (!raw) return
  currentFile.value = raw
  progress.value = 0
}

async function handleUpload() {
  if (!currentFile.value) return
  try {
    await ElMessageBox.confirm(
      '上传新简历会覆盖当前画像，并清空旧的解析记录。是否继续？',
      '确认上传',
      {
        confirmButtonText: '继续上传',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }

  uploading.value = true

  try {
    const result = await uploadUserProfileFile(currentFile.value, (p) => {
      progress.value = p
    })
    lastUploadedFilename.value = result.filename
    lastJobId.value = result.job_id
    ElMessage.success('用户文件上传成功')
    currentFile.value = null
    progress.value = 0

    const parsed = await parseUserProfile(result.job_id)
    showProfileEditor.value = false
    draftProfile.value = parsed.profile || {}
    ensureProfileShape(draftProfile.value)
    missingFields.value = parsed.missing_fields || []
    autoSaved.value = Boolean(parsed.auto_saved)
    fieldConfidence.value = parsed.field_confidence || {}
    followUpQuestions.value = parsed.follow_up_questions || []
    emit('suggested-questions', followUpQuestions.value)
    extractMethod.value = parsed.method || ''
    extractConfidence.value = Number(parsed.confidence || 0)
    ElMessage.success('画像草稿已生成，请确认')
  } catch (err) {
    const msg = err?.response?.data?.error || '上传失败，请稍后重试'
    ElMessage.error(msg)
  } finally {
    uploading.value = false
  }
}

async function loadExistingProfile() {
  try {
    const profileRes = await fetchUserProfile()
    if (profileRes?.profile && Object.keys(profileRes.profile).length > 0) {
      draftProfile.value = profileRes.profile
      ensureProfileShape(draftProfile.value)
      autoSaved.value = true
      showProfileEditor.value = false
    }
  } catch {
    // 忽略初始化错误，不打断用户流程
  }

  try {
    const jobsRes = await fetchMyProfileJobs()
    const latest = (jobsRes.jobs || [])[0]
    if (latest) {
      missingFields.value = latest.missing_fields || []
      extractMethod.value = latest.method || ''
      extractConfidence.value = Number(latest.confidence || 0)
      followUpQuestions.value = latest.follow_up_questions || []
      emit('suggested-questions', followUpQuestions.value)
    }
  } catch {
    // 忽略初始化错误
  }
}

async function handleSaveProfile() {
  if (!draftProfile.value) return
  confirming.value = true
  try {
    await updateUserProfile(draftProfile.value, 'manual_edit')
    ElMessage.success('画像已手动更新')
  } catch (err) {
    const msg = err?.response?.data?.error || '画像更新失败'
    ElMessage.error(msg)
  } finally {
    confirming.value = false
  }
}

function addEducation() {
  draftProfile.value.education_history.push({
    degree_level: '',
    school: '',
    major: '',
    start_year: '',
    end_year: '',
    gpa: null,
    gpa_scale: '',
  })
}

function removeEducation(idx) {
  draftProfile.value.education_history.splice(idx, 1)
}

function addWork() {
  draftProfile.value.work_experience.push({
    company: '',
    role: '',
    start_date: '',
    end_date: '',
    summary: '',
  })
}

function removeWork(idx) {
  draftProfile.value.work_experience.splice(idx, 1)
}

function addLanguageTest() {
  draftProfile.value.language_tests.push({
    test_type: '',
    score: '',
    test_date: '',
  })
}

function removeLanguageTest(idx) {
  draftProfile.value.language_tests.splice(idx, 1)
}

async function handleReparse() {
  if (!lastJobId.value) {
    ElMessage.info('暂无可重新解析的任务，请先上传简历')
    return
  }
  uploading.value = true
  try {
    const parsed = await parseUserProfile(lastJobId.value, { force: true })
    if (parsed.status === 'processing') {
      ElMessage.info(parsed.message || '解析进行中，请稍后再试')
      return
    }
    draftProfile.value = parsed.profile || {}
    ensureProfileShape(draftProfile.value)
    missingFields.value = parsed.missing_fields || []
    autoSaved.value = Boolean(parsed.auto_saved)
    fieldConfidence.value = parsed.field_confidence || {}
    followUpQuestions.value = parsed.follow_up_questions || []
    emit('suggested-questions', followUpQuestions.value)
    extractMethod.value = parsed.method || ''
    extractConfidence.value = Number(parsed.confidence || 0)
    ElMessage.success('已重新解析')
  } catch (err) {
    const msg = err?.response?.data?.error || '重新解析失败'
    ElMessage.error(msg)
  } finally {
    uploading.value = false
  }
}

onMounted(() => {
  loadExistingProfile()
})
</script>

<style scoped>
.profile-upload {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.upload-area :deep(.el-upload),
.upload-area :deep(.el-upload-dragger) {
  width: 100%;
}

.upload-area :deep(.el-upload-dragger) {
  border-radius: 10px;
  padding: 16px;
}

.upload-icon {
  color: var(--accent-color);
  margin-bottom: 6px;
}

.upload-text {
  color: var(--text-primary);
  font-size: 13px;
}

.upload-tip {
  color: var(--text-secondary);
  font-size: 12px;
  margin-top: 4px;
}

.file-item {
  background: var(--bg-tertiary);
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 10px 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.file-name {
  font-size: 13px;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 210px;
}

.uploaded-alert {
  margin-top: 4px;
}

.action-row {
  display: flex;
  gap: 8px;
}

.profile-card {
  margin-top: 6px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.profile-form {
  display: grid;
  grid-template-columns: 1fr 1fr;
  column-gap: 10px;
}

.section-title {
  margin-top: 14px;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--text-secondary);
}

.list-item {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr)) auto;
  gap: 8px;
  margin-bottom: 8px;
}

.confirm-actions {
  margin-top: 10px;
  display: flex;
  justify-content: flex-end;
}

</style>
