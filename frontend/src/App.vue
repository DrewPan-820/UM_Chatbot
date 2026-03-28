<template>
  <AuthPanel v-if="!isAuthed" @authenticated="handleAuthenticated" />

  <div v-else class="app-layout">
    <!-- ========== 侧边栏 ========== -->
    <aside class="sidebar" :class="{ collapsed: sidebarCollapsed }">
      <div class="sidebar-header">
        <el-icon class="logo-icon" :size="24"><ChatDotRound /></el-icon>
        <h2 v-show="!sidebarCollapsed">UM Chatbot</h2>
      </div>

      <div class="sidebar-body">
        <!-- 账号信息 -->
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

        <!-- User 模式：个人文件 + 记忆管理 -->
        <template v-if="!isAdmin">
          <div class="sidebar-section-title">
            <el-icon><FolderOpened /></el-icon>
            <span style="margin-left: 4px">个人文件上传</span>
          </div>
          <ProfileUpload
            ref="profileUploadRef"
            @suggested-questions="handleSuggestedQuestions"
            @focus-chat="handleFocusChat"
            @clear-short-memory="handleClearShortTermMemory"
          />
        </template>

        <el-divider style="margin: 20px 0; border-color: var(--border-color)" />

        <!-- 系统信息 -->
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
        <div class="header-left">
          <el-button
            text
            :icon="sidebarCollapsed ? Expand : Fold"
            @click="sidebarCollapsed = !sidebarCollapsed"
            class="toggle-sidebar-btn"
          />

          <!-- Admin 导航 Tab -->
          <template v-if="isAdmin">
            <div class="nav-tabs">
              <button
                class="nav-tab"
                :class="{ active: activeTab === 'chat' }"
                @click="activeTab = 'chat'"
              >
                <el-icon><ChatDotRound /></el-icon>
                智能问答
              </button>
              <button
                class="nav-tab"
                :class="{ active: activeTab === 'kb' }"
                @click="activeTab = 'kb'"
              >
                <el-icon><FolderOpened /></el-icon>
                知识库管理
              </button>
              <button
                class="nav-tab"
                :class="{ active: activeTab === 'profiles' }"
                @click="activeTab = 'profiles'"
              >
                <el-icon><User /></el-icon>
                画像任务
              </button>
            </div>
          </template>
          <template v-else>
            <h3>留学申请智能问答</h3>
          </template>
        </div>

        <div class="header-actions" v-if="activeTab === 'chat' || !isAdmin">
          <el-button text :icon="Delete" @click="handleClearChat" :disabled="!hasMessages">
            清空对话
          </el-button>
        </div>
      </div>

      <!-- 内容区：按 Tab 切换 -->
      <ChatPanel
        v-show="activeTab === 'chat' || !isAdmin"
        ref="chatPanelRef"
        :profile-follow-ups="profileFollowUps"
        @profile-updated="handleProfileRefresh"
      />
      <AdminKnowledgeBase v-if="isAdmin && activeTab === 'kb'" />
      <AdminProfileJobs v-if="isAdmin && activeTab === 'profiles'" class="profile-jobs-page" />
    </main>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { Expand, Fold, Delete } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import ChatPanel from './components/ChatPanel.vue'
import ProfileUpload from './components/ProfileUpload.vue'
import AdminProfileJobs from './components/AdminProfileJobs.vue'
import AdminKnowledgeBase from './components/AdminKnowledgeBase.vue'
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
const profileUploadRef = ref(null)
const currentUser = ref(null)
const isAuthed = ref(false)
const isAdmin = computed(() => currentUser.value?.role === 'admin')
const profileFollowUps = ref([])
const activeTab = ref('chat')

const hasMessages = computed(() => {
  return chatPanelRef.value?.messages?.length > 0
})

function handleClearChat() {
  if (chatPanelRef.value?.clearLocalChat) {
    chatPanelRef.value.clearLocalChat(true)
  }
}

async function handleClearShortTermMemory() {
  handleClearChat()
}

async function checkBackendStatus() {
  try {
    await apiClient.get('/health', { timeout: 5000 })
    backendStatus.value = 'online'
  } catch (err) {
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

function handleProfileRefresh() {
  if (profileUploadRef.value?.loadExistingProfile) {
    profileUploadRef.value.loadExistingProfile()
  }
}

async function handleLogout() {
  try {
    await logout()
  } catch {
    // ignore
  } finally {
    clearAuthSession()
    currentUser.value = null
    isAuthed.value = false
    activeTab.value = 'chat'
    handleClearChat()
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

/* ---- Header ---- */
.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.header-actions :deep(.el-button) {
  color: var(--text-secondary);
}

.header-actions :deep(.el-button:hover) {
  color: var(--text-primary);
}

/* ---- Nav Tabs ---- */
.nav-tabs {
  display: flex;
  gap: 4px;
  background: var(--bg-tertiary);
  border-radius: 8px;
  padding: 3px;
}

.nav-tab {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 6px 14px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  cursor: pointer;
  transition: all 0.2s;
  white-space: nowrap;
}

.nav-tab:hover {
  color: var(--text-primary);
  background: rgba(255, 255, 255, 0.05);
}

.nav-tab.active {
  color: var(--text-primary);
  background: var(--bg-secondary);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3);
}

.nav-tab .el-icon {
  font-size: 14px;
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

/* ---- Admin 画像任务全屏视图 ---- */
.profile-jobs-page {
  padding: 24px 32px;
  overflow-y: auto;
  flex: 1;
}

.profile-jobs-page :deep(.admin-jobs) {
  border: none;
  padding: 0;
  background: transparent;
}

.profile-jobs-page :deep(.job-list) {
  max-height: none;
}
</style>
