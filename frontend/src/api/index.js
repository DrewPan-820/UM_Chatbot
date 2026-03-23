/**
 * API 服务层
 * 封装与后端 Django REST 接口的通信。
 */
import axios from 'axios'

const TOKEN_KEY = 'um_auth_token'
const ROLE_KEY = 'um_user_role'
const USERNAME_KEY = 'um_username'

export const apiClient = axios.create({
  baseURL: '/api',
  timeout: 120000,
  headers: {
    'Content-Type': 'application/json',
  },
})

export function getAuthToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function getCurrentRole() {
  return localStorage.getItem(ROLE_KEY) || 'user'
}

export function getCurrentUsername() {
  return localStorage.getItem(USERNAME_KEY) || ''
}

export function saveAuthSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(ROLE_KEY, user?.role || 'user')
  localStorage.setItem(USERNAME_KEY, user?.username || '')
}

export function clearAuthSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(ROLE_KEY)
  localStorage.removeItem(USERNAME_KEY)
}

apiClient.interceptors.request.use((config) => {
  const token = getAuthToken()
  if (token) {
    config.headers.Authorization = `Token ${token}`
  }
  config.headers['X-User-Role'] = getCurrentRole()
  return config
})

export async function register(username, password, role = 'user', adminInviteCode = '') {
  const { data } = await apiClient.post('/auth/register', {
    username,
    password,
    role,
    admin_invite_code: adminInviteCode,
  })
  return data
}

export async function login(username, password) {
  const { data } = await apiClient.post('/auth/login', { username, password })
  return data
}

export async function fetchMe() {
  const { data } = await apiClient.get('/auth/me')
  return data
}

export async function logout() {
  const { data } = await apiClient.post('/auth/logout')
  return data
}

/**
 * SSE 流式聊天接口（Agent 版）
 *
 * 通过 fetch + ReadableStream 消费后端 Server-Sent Events，
 * 实时回调 Agent 各阶段事件。
 *
 * @param {string} question        - 用户提问
 * @param {Array}  chatHistory     - 对话历史（保留兼容，Agent 通过 session 管理历史）
 * @param {string} sessionId       - 会话 ID（用于 Agent 多轮状态持久化）
 * @param {Object} callbacks       - 事件回调
 * @param {Function} callbacks.thought     - ({content}) => void  Agent 思考过程
 * @param {Function} callbacks.tool_call   - ({tool, args}) => void  工具调用
 * @param {Function} callbacks.tool_result - ({tool, result_preview}) => void  工具结果
 * @param {Function} callbacks.answer      - ({content}) => void  最终回答
 * @param {Function} callbacks.meta        - ({sources, tools_used, session_id}) => void
 * @param {Function} callbacks.done        - ({}) => void
 * @param {Function} callbacks.error       - ({message}) => void
 * @param {Function} callbacks.status      - ({stage, message}) => void  兼容旧版
 * @param {Function} callbacks.reasoning   - ({content}) => void  兼容旧版
 */
export async function sendMessageStream(
  question,
  chatHistory = [],
  sessionId = '',
  callbacks = {},
) {
  const token = getAuthToken()
  const role = getCurrentRole()
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Token ${token}` } : {}),
      'X-User-Role': role,
    },
    body: JSON.stringify({
      question,
      chat_history: chatHistory,
      session_id: sessionId,
    }),
  })

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${response.statusText}`)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })

    // SSE 事件以 \n\n 分隔
    const parts = buffer.split('\n\n')
    buffer = parts.pop() // 保留最后一段不完整的数据

    for (const part of parts) {
      if (!part.trim()) continue

      let eventType = ''
      let dataStr = ''

      for (const line of part.split('\n')) {
        if (line.startsWith('event: ')) {
          eventType = line.slice(7).trim()
        } else if (line.startsWith('data: ')) {
          dataStr = line.slice(6)
        }
      }

      if (eventType && dataStr) {
        try {
          const data = JSON.parse(dataStr)
          if (callbacks[eventType]) {
            callbacks[eventType](data)
          }
        } catch (e) {
          console.warn('[SSE] JSON 解析失败:', e, dataStr)
        }
      }
    }
  }
}

/**
 * 恢复被 Human-in-the-Loop 暂停的 Agent 执行（SSE 流式）
 *
 * 用户在冲突确认卡片中做出选择后，调用此函数将选择结果传回后端，
 * Agent 从 interrupt() 处恢复继续执行。
 *
 * @param {string} sessionId    - 被暂停的会话 ID
 * @param {Object} userChoice   - 用户选择的最终字段值
 * @param {Object} callbacks    - SSE 事件回调（同 sendMessageStream）
 */
export async function resumeChat(sessionId, userChoice, callbacks = {}) {
  const token = getAuthToken()
  const role = getCurrentRole()
  const response = await fetch('/api/chat/resume', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Token ${token}` } : {}),
      'X-User-Role': role,
    },
    body: JSON.stringify({
      session_id: sessionId,
      user_choice: userChoice,
    }),
  })

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${response.statusText}`)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })

    const parts = buffer.split('\n\n')
    buffer = parts.pop()

    for (const part of parts) {
      if (!part.trim()) continue

      let eventType = ''
      let dataStr = ''

      for (const line of part.split('\n')) {
        if (line.startsWith('event: ')) {
          eventType = line.slice(7).trim()
        } else if (line.startsWith('data: ')) {
          dataStr = line.slice(6)
        }
      }

      if (eventType && dataStr) {
        try {
          const data = JSON.parse(dataStr)
          if (callbacks[eventType]) {
            callbacks[eventType](data)
          }
        } catch (e) {
          console.warn('[SSE resume] JSON 解析失败:', e, dataStr)
        }
      }
    }
  }
}

/**
 * 上传文档文件
 * @param {File} file - 要上传的文件
 * @param {Function} onProgress - 上传进度回调
 * @returns {Promise<{message: string, filename: string, chunk_count: number}>}
 */
export async function uploadDocument(file, onProgress = null, { faculty = '', programme = '' } = {}) {
  const formData = new FormData()
  formData.append('file', file)
  if (faculty) formData.append('faculty', faculty)
  if (programme) formData.append('programme', programme)

  const { data } = await apiClient.post('/upload', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    timeout: 600000,
    onUploadProgress: onProgress
      ? (e) => onProgress(Math.round((e.loaded / e.total) * 100))
      : undefined,
  })
  return data
}

/**
 * 上传用户个人文件（用于后续 OCR/画像构建）
 * @param {File} file - 用户文件
 * @param {Function} onProgress - 上传进度回调
 * @returns {Promise<{message: string, file_id: string, filename: string, stored_filename: string}>}
 */
export async function uploadUserProfileFile(file, onProgress = null) {
  const formData = new FormData()
  formData.append('file', file)

  const { data } = await apiClient.post('/profile/upload', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    timeout: 180000,
    onUploadProgress: onProgress
      ? (e) => onProgress(Math.round((e.loaded / e.total) * 100))
      : undefined,
  })
  return data
}

export async function parseUserProfile(jobId, options = {}) {
  const force = options.force ? '?force=1' : ''
  const { data } = await apiClient.post(`/profile/parse/${jobId}${force}`)
  return data
}

export async function confirmUserProfile(jobId, profile) {
  const { data } = await apiClient.post('/profile/confirm', {
    job_id: jobId,
    profile,
  })
  return data
}

export async function fetchUserProfile() {
  const { data } = await apiClient.get('/profile/me')
  return data
}

export async function updateUserProfile(profile, source = 'manual_edit') {
  const { data } = await apiClient.put('/profile/me', { profile, source })
  return data
}

export async function fetchUserProfileVersions() {
  const { data } = await apiClient.get('/profile/versions')
  return data
}

export async function fetchMyProfileJobs() {
  const { data } = await apiClient.get('/profile/jobs')
  return data
}

export async function fetchAdminProfileJobs() {
  const { data } = await apiClient.get('/admin/profile-jobs')
  return data
}

export async function fetchAdminKnowledgeDocuments() {
  const { data } = await apiClient.get('/admin/kb/documents')
  return data
}

export async function deleteAdminKnowledgeDocument(documentId) {
  const { data } = await apiClient.delete(`/admin/kb/documents/${documentId}`)
  return data
}

export async function rebuildAdminKnowledgeDocument(documentId) {
  const { data } = await apiClient.post(`/admin/kb/documents/${documentId}/rebuild`)
  return data
}

export async function fetchChatSessions() {
  const { data } = await apiClient.get('/chat/sessions')
  return data
}

export async function fetchChatHistory(sessionId) {
  const { data } = await apiClient.get(`/chat/history/${sessionId}`)
  return data
}

export async function clearAllChatHistory() {
  const { data } = await apiClient.delete('/chat/history')
  return data
}

export async function fetchMemoryCount() {
  const { data } = await apiClient.get('/memory')
  return data
}

export async function clearAllMemory() {
  const { data } = await apiClient.delete('/memory')
  return data
}

export default apiClient
