<template>
  <AuthPanel v-if="!isAuthed" @authenticated="handleAuthenticated" />

  <div v-else class="app-layout">
    <!-- ========== 侧边栏 ========== -->
    <aside class="sidebar" :class="{ collapsed: sidebarCollapsed }">
      <div class="sidebar-header">
        <el-icon class="logo-icon" :size="24"><ChatDotRound /></el-icon>
        <h2 v-show="!sidebarCollapsed">UM Chatbox</h2>
      </div>

      <div class="sidebar-body">
        <div class="sidebar-section-title">
          <el-icon><User /></el-icon>
          <span style="margin-left: 4px">当前账号</span>
        </div>
        <div class="account-panel">
          <div class="account-row">
            <span class="info-label">用户名</span>
            <span class="account-value">{{ currentUser?.username || '-' }}</span>
          </div>
          <div class="account-row">
            <span class="info-label">角色</span>
            <el-tag size="small" effect="plain" round>
              {{ isAdmin ? 'admin' : 'user' }}
            </el-tag>
          </div>
          <el-button text size="small" type="danger" @click="handleLogout">退出登录</el-button>
        </div>

        <!-- 文档管理区 -->
        <div class="sidebar-section-title">
          <el-icon><FolderOpened /></el-icon>
          <span style="margin-left: 4px">
            {{ isAdmin ? '知识库文档（Admin）' : '个人文件上传（User）' }}
          </span>
        </div>
        <FileUpload v-if="isAdmin" />
        <ProfileUpload
          v-else
          @suggested-questions="handleSuggestedQuestions"
          @focus-chat="handleFocusChat"
        />
        <AdminProfileJobs v-if="isAdmin" />

        <!-- 分割线 -->
        <el-divider style="margin: 20px 0; border-color: var(--border-color)" />

        <!-- 设置信息 -->
        <div class="sidebar-section-title">
          <el-icon><InfoFilled /></el-icon>
          <span style="margin-left: 4px">系统信息</span>
        </div>
        <div class="system-info">
          <div class="info-row">
            <span class="info-label">后端状态</span>
            <el-tag :type="backendStatus === 'online' ? 'success' : 'danger'" size="small" effect="dark" round>
              {{ backendStatus === 'online' ? '在线' : '离线' }}
            </el-tag>
          </div>
          <div class="info-row">
            <span class="info-label">向量数据库</span>
            <el-tag type="info" size="small" effect="plain" round>Weaviate Cloud</el-tag>
          </div>
        </div>
      </div>
    </aside>

    <!-- ========== 主内容区 ========== -->
    <main class="main-content">
      <div class="main-header">
        <div style="display: flex; align-items: center; gap: 10px">
          <el-button
            text
            :icon="sidebarCollapsed ? Expand : Fold"
            @click="sidebarCollapsed = !sidebarCollapsed"
            class="toggle-sidebar-btn"
          />
          <h3>留学申请智能问答</h3>
          <el-tag size="small" effect="plain" round>
            {{ isAdmin ? 'Admin 视图' : 'User 视图' }}
          </el-tag>
        </div>
        <div class="header-actions">
          <el-button text :icon="Delete" @click="handleClearChat" :disabled="!hasMessages">
            清空对话
          </el-button>
        </div>
      </div>

      <ChatPanel ref="chatPanelRef" :profile-follow-ups="profileFollowUps" />
    </main>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { Expand, Fold, Delete } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import ChatPanel from './components/ChatPanel.vue'
import FileUpload from './components/FileUpload.vue'
import ProfileUpload from './components/ProfileUpload.vue'
import AdminProfileJobs from './components/AdminProfileJobs.vue'
import AuthPanel from './components/AuthPanel.vue'
import {
  apiClient,
  clearAuthSession,
  fetchMe,
  getAuthToken,
  logout,
  saveAuthSession,
} from './api/index.js'

const sidebarCollapsed = ref(false)
const backendStatus = ref('checking')
const chatPanelRef = ref(null)
const currentUser = ref(null)
const isAuthed = ref(false)
const isAdmin = computed(() => currentUser.value?.role === 'admin')
const profileFollowUps = ref([])

const hasMessages = computed(() => {
  return chatPanelRef.value?.messages?.length > 0
})

function handleClearChat() {
  if (chatPanelRef.value) {
    chatPanelRef.value.messages = []
    chatPanelRef.value.sessionId = ''
  }
}

// 检测后端状态（轻量 GET 请求，不走 RAG 链）
async function checkBackendStatus() {
  try {
    await apiClient.get('/health', { timeout: 5000 })
    backendStatus.value = 'online'
  } catch (err) {
    // 有 HTTP 响应说明后端在线（即使是 4xx/5xx）
    if (err.response) {
      backendStatus.value = 'online'
    } else {
      backendStatus.value = 'offline'
    }
  }
}

async function initAuth() {
  const token = getAuthToken()
  if (!token) {
    isAuthed.value = false
    currentUser.value = null
    return
  }
  try {
    const me = await fetchMe()
    currentUser.value = me
    isAuthed.value = true
  } catch {
    clearAuthSession()
    isAuthed.value = false
    currentUser.value = null
  }
}

function handleAuthenticated(payload) {
  saveAuthSession(payload.token, payload.user)
  currentUser.value = payload.user
  isAuthed.value = true
}

function handleSuggestedQuestions(questions) {
  profileFollowUps.value = Array.isArray(questions) ? questions : []
}

function handleFocusChat() {
  sidebarCollapsed.value = true
}

async function handleLogout() {
  try {
    await logout()
  } catch {
    // 忽略后端退出失败，前端仍清理本地会话
  } finally {
    clearAuthSession()
    currentUser.value = null
    isAuthed.value = false
    if (chatPanelRef.value) {
      chatPanelRef.value.messages = []
      chatPanelRef.value.sessionId = ''
    }
    ElMessage.success('已退出登录')
  }
}

onMounted(() => {
  checkBackendStatus()
  initAuth()
})
</script>

<style scoped>
/* ---- 侧边栏折叠 ---- */
.sidebar {
  transition: width 0.3s ease, min-width 0.3s ease;
}

.sidebar.collapsed {
  width: 0;
  min-width: 0;
  overflow: hidden;
  border-right: none;
}

/* ---- 切换按钮 ---- */
.toggle-sidebar-btn {
  color: var(--text-secondary) !important;
  font-size: 18px;
}

.toggle-sidebar-btn:hover {
  color: var(--text-primary) !important;
}

/* ---- Header 操作 ---- */
.header-actions :deep(.el-button) {
  color: var(--text-secondary);
}

.header-actions :deep(.el-button:hover) {
  color: var(--text-primary);
}

/* ---- 系统信息 ---- */
.system-info {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.info-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 0;
}

.info-label {
  font-size: 13px;
  color: var(--text-secondary);
}

.account-panel {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
}

.account-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.account-value {
  color: var(--text-primary);
  font-size: 13px;
}
</style>
