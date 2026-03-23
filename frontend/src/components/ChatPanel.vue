<template>
  <div class="chat-panel">
    <!-- 消息列表 -->
    <div class="chat-messages" ref="messagesContainer">
      <!-- 欢迎消息 -->
      <div v-if="messages.length === 0" class="welcome-message">
        <el-icon :size="48" color="#58a6ff"><ChatDotRound /></el-icon>
        <h2>UM Application Chatbox</h2>
        <p>你好！我是留学申请顾问 AI 助手。请先在左侧上传相关文档，然后向我提问。</p>
        <div class="quick-questions">
          <el-tag
            v-for="q in displayedQuickQuestions"
            :key="q"
            class="quick-tag"
            effect="plain"
            round
            @click="handleQuickQuestion(q)"
          >
            {{ q }}
          </el-tag>
        </div>
      </div>

      <!-- 对话消息 -->
      <div
        v-for="(msg, index) in messages"
        :key="index"
        class="message-item"
        :class="msg.role"
      >
        <div class="message-avatar">
          <el-icon v-if="msg.role === 'user'" :size="20"><User /></el-icon>
          <el-icon v-else :size="20"><Monitor /></el-icon>
        </div>
        <div class="message-content">
          <div class="message-role">
            {{ msg.role === 'user' ? '你' : 'AI 助手' }}
            <el-tag
              v-if="msg.role === 'assistant' && msg.responseTimeSec != null"
              size="small"
              effect="plain"
              round
              class="latency-tag"
            >
              耗时 {{ msg.responseTimeSec.toFixed(1) }}s
            </el-tag>
            <!-- 置信度标签（回答完成后显示） -->
            <el-tag
              v-if="msg.role === 'assistant' && !msg.isStreaming && msg.confidence > 0"
              :type="confidenceType(msg.confidence)"
              size="small"
              effect="plain"
              round
              class="confidence-tag"
            >
              置信度 {{ Math.round(msg.confidence * 100) }}%
            </el-tag>
          </div>

          <!-- Agent 工具调用过程 -->
          <div v-if="msg.agentSteps && msg.agentSteps.length > 0" class="agent-steps">
            <!-- 流式阶段：紧凑时间线 -->
            <div v-if="msg.isStreaming" class="agent-timeline">
              <div
                v-for="(step, si) in msg.agentSteps"
                :key="si"
                class="timeline-item"
                :class="step.type"
              >
                <span class="timeline-dot" :class="step.type"></span>
                <span class="timeline-text">{{ truncateStep(step.text) }}</span>
              </div>
              <div v-if="!msg.content" class="timeline-item active">
                <span class="timeline-dot-pulse"></span>
                <span class="timeline-text dim">处理中…</span>
              </div>
            </div>
            <!-- 完成后：可折叠 -->
            <el-collapse v-else v-model="msg.reasoningActive">
              <el-collapse-item name="reasoning">
                <template #title>
                  <span class="agent-collapse-title">
                    <span class="agent-collapse-icon">⚡</span>
                    已使用 {{ msg.toolsUsed?.length || 0 }} 个工具 · {{ msg.agentSteps.length }} 步
                  </span>
                </template>
                <div class="agent-timeline">
                  <div
                    v-for="(step, si) in msg.agentSteps"
                    :key="si"
                    class="timeline-item"
                    :class="step.type"
                  >
                    <span class="timeline-dot" :class="step.type"></span>
                    <span class="timeline-text">{{ truncateStep(step.text) }}</span>
                  </div>
                </div>
              </el-collapse-item>
            </el-collapse>
          </div>

          <!-- 兼容旧版：流式状态指示器 -->
          <div v-else-if="msg.isStreaming && msg.status" class="stream-status">
            <span class="status-dot"></span>
            <span>{{ msg.status }}</span>
          </div>

          <!-- 兼容旧版：CoT 思考过程 -->
          <div v-if="msg.reasoning" class="message-reasoning">
            <div v-if="msg.isStreaming" class="reasoning-box">
              <div class="reasoning-header">
                <el-icon><MagicStick /></el-icon>
                <span>💭 思考过程</span>
              </div>
              <div class="reasoning-content" v-html="renderMarkdown(msg.reasoning)"></div>
            </div>
            <el-collapse v-else v-model="msg.reasoningActive">
              <el-collapse-item name="reasoning">
                <template #title>
                  <el-icon><MagicStick /></el-icon>
                  <span style="margin-left: 6px">💭 思考过程</span>
                </template>
                <div class="reasoning-content" v-html="renderMarkdown(msg.reasoning)"></div>
              </el-collapse-item>
            </el-collapse>
          </div>

          <!-- 画像冲突确认卡片 -->
          <div v-if="msg.conflictData && !msg.conflictData.resolved" class="conflict-card">
            <div class="conflict-card-header">
              <span class="conflict-icon">⚠️</span>
              <span>发现画像信息冲突，请选择保留哪个值：</span>
            </div>
            <div
              v-for="(val, key) in msg.conflictData.conflicts"
              :key="key"
              class="conflict-field"
            >
              <div class="conflict-field-name">{{ key }}</div>
              <div class="conflict-options">
                <label
                  class="conflict-option"
                  :class="{ active: msg.conflictData.choices[key] === 'current' }"
                  @click="msg.conflictData.choices[key] = 'current'"
                >
                  <span class="option-radio">{{ msg.conflictData.choices[key] === 'current' ? '●' : '○' }}</span>
                  <span class="option-label">保留现有</span>
                  <span class="option-value">{{ val.current }}</span>
                  <span v-if="val.current_source" class="option-source">{{ val.current_source }}</span>
                </label>
                <label
                  class="conflict-option"
                  :class="{ active: msg.conflictData.choices[key] === 'new' }"
                  @click="msg.conflictData.choices[key] = 'new'"
                >
                  <span class="option-radio">{{ msg.conflictData.choices[key] === 'new' ? '●' : '○' }}</span>
                  <span class="option-label">使用新值</span>
                  <span class="option-value">{{ val.new }}</span>
                  <span v-if="val.new_source" class="option-source">{{ val.new_source }}</span>
                </label>
              </div>
            </div>
            <div v-if="msg.conflictData.autoApplied && Object.keys(msg.conflictData.autoApplied).length" class="conflict-auto-note">
              ✅ 以下新字段已自动追加：{{ Object.keys(msg.conflictData.autoApplied).join('、') }}
            </div>
            <div class="conflict-actions">
              <el-button
                type="primary"
                size="small"
                @click="handleResolveConflict(msg)"
                :loading="msg.conflictData.resolving"
              >
                确认选择
              </el-button>
            </div>
          </div>
          <div v-else-if="msg.conflictData && msg.conflictData.resolved" class="conflict-resolved">
            ✅ 画像已更新
          </div>

          <!-- 回答文本（含打字光标） -->
          <div
            v-if="msg.role === 'assistant' && (msg.content || msg.isStreaming)"
            class="message-text markdown-body"
          >
            <span v-html="renderMarkdown(msg.content)"></span>
            <span v-if="msg.isTyping" class="typing-cursor">▌</span>
          </div>
          <div v-else-if="msg.role === 'user'" class="message-text">{{ msg.content }}</div>

          <!-- 引用来源（完成后显示） -->
          <div v-if="!msg.isStreaming && msg.sources && msg.sources.length > 0" class="message-sources">
            <el-collapse>
              <el-collapse-item>
                <template #title>
                  <el-icon><Document /></el-icon>
                  <span style="margin-left: 6px">引用来源 ({{ msg.sources.length }})</span>
                </template>
                <div
                  v-for="(src, si) in msg.sources"
                  :key="si"
                  class="source-item"
                >
                  <div class="source-meta" v-if="src.metadata">
                    <el-tag size="small" type="info">
                      {{ src.metadata.source || '文档' }}
                    </el-tag>
                    <span v-if="src.metadata.page != null" class="source-page">
                      第 {{ src.metadata.page + 1 }} 页
                    </span>
                  </div>
                  <div class="source-content">{{ truncate(src.content, 200) }}</div>
                </div>
              </el-collapse-item>
            </el-collapse>
          </div>
        </div>
      </div>
    </div>

    <!-- 输入区域 -->
    <div class="chat-input-area">
      <div class="input-wrapper">
        <el-button
          class="attach-btn"
          :icon="Paperclip"
          :disabled="loading || uploading"
          :loading="uploading"
          @click="triggerFileInput"
          circle
          text
          title="上传简历附件"
        />
        <input
          ref="fileInputRef"
          type="file"
          accept=".pdf,.doc,.docx,.png,.jpg,.jpeg"
          style="display: none"
          @change="handleFileSelected"
        />
        <el-input
          v-model="inputText"
          type="textarea"
          :autosize="{ minRows: 1, maxRows: 4 }"
          placeholder="输入你的问题…"
          resize="none"
          @keydown.enter.exact.prevent="handleSend"
          :disabled="loading"
        />
        <el-button
          class="send-btn"
          type="primary"
          :icon="Promotion"
          :loading="loading"
          :disabled="!inputText.trim() || loading"
          @click="handleSend"
          circle
        />
      </div>
      <div class="input-hint">
        按 Enter 发送，Shift + Enter 换行 · 📎 可上传简历
      </div>
      <div v-if="props.profileFollowUps && props.profileFollowUps.length > 0" class="profile-hints">
        <span class="hint-label">画像补问建议：</span>
        <el-tag
          v-for="q in props.profileFollowUps"
          :key="q"
          class="quick-tag"
          effect="plain"
          round
          @click="handleQuickQuestion(q)"
        >
          {{ q }}
        </el-tag>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, nextTick, onMounted } from 'vue'
import { Promotion, Paperclip } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { sendMessageStream, resumeChat, uploadUserProfileFile, fetchChatHistory } from '../api/index.js'
import MarkdownIt from 'markdown-it'

const SESSION_KEY = 'um_chat_session_id'

const emit = defineEmits(['profile-updated'])

const props = defineProps({
  profileFollowUps: {
    type: Array,
    default: () => [],
  },
})

const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
})

const messages = ref([])
const inputText = ref('')
const loading = ref(false)
const uploading = ref(false)
const messagesContainer = ref(null)
const sessionId = ref(localStorage.getItem(SESSION_KEY) || '')
const fileInputRef = ref(null)

const toolLabelsMap = {
  search_knowledge_base: '检索知识库',
  get_user_profile: '查询用户画像',
  update_user_profile: '更新用户画像',
  parse_resume: '解析简历',
  manage_memory: '保存记忆',
  search_memory: '搜索记忆',
}

const quickQuestions = [
  '申请需要准备哪些材料？',
  '录取要求是什么？',
  '申请截止日期是什么时候？',
]

const displayedQuickQuestions = computed(() => {
  const merged = [...quickQuestions, ...props.profileFollowUps]
  return [...new Set(merged)].slice(0, 8)
})

onMounted(async () => {
  if (sessionId.value) {
    try {
      const { messages: history } = await fetchChatHistory(sessionId.value)
      if (history && history.length > 0) {
        messages.value = history.map(m => ({
          role: m.role,
          content: m.content,
          reasoning: '',
          confidence: 0,
          responseTimeSec: null,
          sources: m.sources || [],
          status: '',
          isStreaming: false,
          isTyping: false,
          reasoningActive: [],
          agentSteps: m.agent_steps || [],
          toolsUsed: [],
          conflictData: null,
        }))
        await scrollToBottom()
      }
    } catch (e) {
      console.debug('加载聊天历史失败:', e)
    }
  }
})

function persistSession(id) {
  if (id) {
    localStorage.setItem(SESSION_KEY, id)
  }
}

function renderMarkdown(text) {
  const cleaned = (text || '').replace(/<br\s*\/?>/gi, '\n')
  return md.render(cleaned)
}

function confidenceType(confidence) {
  if (confidence >= 0.8) return 'success'
  if (confidence >= 0.5) return 'warning'
  return 'danger'
}

function truncate(str, maxLen) {
  if (!str) return ''
  return str.length > maxLen ? str.slice(0, maxLen) + '…' : str
}

function truncateStep(str) {
  if (!str) return ''
  return str.length > 80 ? str.slice(0, 78) + '…' : str
}

async function scrollToBottom() {
  await nextTick()
  const container = messagesContainer.value
  if (container) {
    container.scrollTop = container.scrollHeight
  }
}

/**
 * 打字动画：将全文逐字显示到消息对象上
 * @param {Object} msg   - 消息响应对象（reactive）
 * @param {string} text  - 完整文本
 * @param {number} speed - 每批字符间隔 (ms)
 */
function typeWriter(msg, text, speed = 18) {
  return new Promise((resolve) => {
    let i = 0
    msg.isTyping = true
    const step = () => {
      const chunkEnd = Math.min(i + 3, text.length)
      msg.content = text.slice(0, chunkEnd)
      i = chunkEnd
      scrollToBottom()
      if (i >= text.length) {
        msg.isTyping = false
        resolve()
      } else {
        setTimeout(step, speed)
      }
    }
    step()
  })
}

function triggerFileInput() {
  fileInputRef.value?.click()
}

async function handleResolveConflict(msg) {
  const cd = msg.conflictData
  if (!cd || cd.resolved) return
  cd.resolving = true

  const resolved = {}
  for (const [key, choice] of Object.entries(cd.choices)) {
    const val = cd.conflicts[key]
    resolved[key] = choice === 'new' ? val.new : val.current
  }

  const resumeMsg = {
    role: 'assistant',
    content: '',
    reasoning: '',
    confidence: 0,
    responseTimeSec: null,
    sources: [],
    status: '',
    isStreaming: true,
    isTyping: false,
    reasoningActive: ['reasoning'],
    agentSteps: [{ type: 'thought', text: '正在根据你的选择更新画像…' }],
    toolsUsed: [],
    conflictData: null,
  }
  messages.value.push(resumeMsg)
  const rMsg = messages.value[messages.value.length - 1]
  loading.value = true
  await scrollToBottom()

  let fullAnswer = ''

  try {
    await resumeChat(sessionId.value, resolved, {
      thought: (data) => {
        rMsg.agentSteps.push({ type: 'thought', text: data.content })
        scrollToBottom()
      },
      tool_call: (data) => {
        const label = toolLabelsMap[data.tool] || data.tool
        const mainArg = data.args?.query || data.args?.fields
          ? (data.args.query || JSON.stringify(data.args.fields).slice(0, 40))
          : ''
        rMsg.agentSteps.push({
          type: 'tool_call',
          text: mainArg ? `${label}：${mainArg}` : label,
        })
        scrollToBottom()
      },
      tool_result: (data) => {
        const preview = (data.result_preview || '').replace(/Error:.*$/s, '遇到错误，将重试')
        rMsg.agentSteps.push({
          type: 'tool_result',
          text: `${data.tool}：${preview}`,
        })
        scrollToBottom()
      },
      answer: (data) => {
        fullAnswer = data.content
      },
      meta: (data) => {
        if (data.sources?.length) rMsg.sources = data.sources
        if (data.session_id) {
          sessionId.value = data.session_id
          persistSession(data.session_id)
        }
      },
      done: () => {},
      error: (data) => {
        rMsg.content = data.message || '恢复执行失败'
        rMsg.isStreaming = false
        rMsg.status = 'error'
      },
    })

    if (fullAnswer) {
      rMsg.content = fullAnswer
    }
    rMsg.isStreaming = false
    rMsg.reasoningActive = []
    cd.resolved = true
    emit('profile-updated')
    ElMessage.success('画像已更新')
  } catch (err) {
    rMsg.content = '恢复执行失败，请重试'
    rMsg.isStreaming = false
    rMsg.status = 'error'
    cd.resolving = false
    ElMessage.error('恢复执行失败')
  } finally {
    cd.resolving = false
    loading.value = false
    await scrollToBottom()
  }
}

async function handleFileSelected(e) {
  const file = e.target.files?.[0]
  if (!file) return
  fileInputRef.value.value = ''

  uploading.value = true
  try {
    const result = await uploadUserProfileFile(file)
    ElMessage.success(`简历上传成功：${result.filename}`)
    emit('profile-updated')
    inputText.value = `我刚上传了简历（${file.name}），请帮我解析并建立画像。`
    await handleSend()
  } catch (err) {
    const msg = err?.response?.data?.error || '简历上传失败，请稍后重试'
    ElMessage.error(msg)
  } finally {
    uploading.value = false
  }
}

function handleQuickQuestion(q) {
  inputText.value = q
  handleSend()
}

function clearLocalChat(resetSession = true) {
  messages.value = []
  if (resetSession) {
    sessionId.value = ''
    localStorage.removeItem(SESSION_KEY)
  }
}

async function handleSend() {
  const question = inputText.value.trim()
  if (!question || loading.value) return

  // 添加用户消息
  messages.value.push({ role: 'user', content: question })
  inputText.value = ''
  loading.value = true
  await scrollToBottom()

  // 构造 chat_history（最近 10 轮）
  const history = messages.value
    .slice(-20)
    .filter((m) => m.role === 'user' || m.role === 'assistant')
    .map((m) => ({ role: m.role, content: m.content }))
  history.pop() // 去掉当前问题

  // 创建 AI 消息占位符
  const assistantMsg = {
    role: 'assistant',
    content: '',
    reasoning: '',
    confidence: 0,
    responseTimeSec: null,
    sources: [],
    status: '',
    isStreaming: true,
    isTyping: false,
    reasoningActive: ['reasoning'],
    agentSteps: [],
    toolsUsed: [],
    conflictData: null,
  }
  messages.value.push(assistantMsg)
  // 获取引用（Vue 3 对数组内对象做 reactive 代理）
  const msg = messages.value[messages.value.length - 1]
  await scrollToBottom()

  let fullAnswer = ''
  const requestStart = performance.now()
  let doneAt = null

  try {
    await sendMessageStream(question, history, sessionId.value, {
      // ---- Agent 思考过程 ----
      thought: (data) => {
        msg.agentSteps.push({ type: 'thought', text: data.content })
        scrollToBottom()
      },
      // ---- Agent 工具调用 ----
      tool_call: (data) => {
        const label = toolLabelsMap[data.tool] || data.tool
        const mainArg = data.args?.query || data.args?.fields
          ? (data.args.query || JSON.stringify(data.args.fields).slice(0, 40))
          : ''
        msg.agentSteps.push({
          type: 'tool_call',
          text: mainArg ? `${label}：${mainArg}` : label,
        })
        scrollToBottom()
      },
      // ---- Agent 工具结果 ----
      tool_result: (data) => {
        const preview = (data.result_preview || '').replace(/Error:.*$/s, '遇到错误，将重试')
        msg.agentSteps.push({
          type: 'tool_result',
          text: preview,
        })
        scrollToBottom()
      },
      // ---- 画像冲突（interrupt 暂停，等待用户确认） ----
      profile_conflict: (data) => {
        if (data.conflicts && Object.keys(data.conflicts).length > 0) {
          msg.conflictData = {
            conflicts: data.conflicts,
            autoApplied: data.auto_applied || null,
            choices: Object.fromEntries(
              Object.keys(data.conflicts).map(k => [k, 'new'])
            ),
            resolved: false,
          }
          msg.isStreaming = false
          msg.reasoningActive = []
          msg.content = ''
        }
        scrollToBottom()
      },
      // ---- 完整回答（稍后做打字动画） ----
      answer: (data) => {
        fullAnswer = data.content
      },
      // ---- 元信息 ----
      meta: (data) => {
        msg.confidence = data.confidence || 0
        msg.sources = data.sources || []
        msg.toolsUsed = data.tools_used || []
        if (data.session_id) {
          sessionId.value = data.session_id
          persistSession(data.session_id)
        }
      },
      // ---- 完成 ----
      done: () => {
        doneAt = performance.now()
        msg.responseTimeSec = (doneAt - requestStart) / 1000
      },
      // ---- 错误 ----
      error: (data) => {
        msg.content = `⚠️ ${data.message}`
        msg.isStreaming = false
        msg.status = ''
        msg.responseTimeSec = null
      },
      // ---- 兼容旧版事件 ----
      status: (data) => {
        msg.status = data.message
        scrollToBottom()
      },
      reasoning: (data) => {
        msg.reasoning = data.content
        scrollToBottom()
      },
    })

    if (doneAt == null) {
      doneAt = performance.now()
      msg.responseTimeSec = (doneAt - requestStart) / 1000
    }

    // SSE 流结束，开始打字动画输出回答
    msg.status = ''
    if (fullAnswer) {
      await typeWriter(msg, fullAnswer)
    }
  } catch (err) {
    console.error('流式聊天请求失败:', err)
    if (err instanceof TypeError) {
      msg.content = '⚠️ 连接中断，后端服务可能已重启，请刷新页面后重试。'
    } else if (err.message?.startsWith('HTTP')) {
      msg.content = `⚠️ 服务器错误：${err.message}`
    } else {
      msg.content = '⚠️ 请求异常，请稍后重试。'
    }
  } finally {
    msg.isStreaming = false
    msg.isTyping = false
    loading.value = false
    await scrollToBottom()
  }
}

defineExpose({
  messages,
  sessionId,
  clearLocalChat,
})
</script>

<style scoped>
.chat-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: hidden;
}

/* ---- 消息列表 ---- */
.chat-messages {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

/* ---- 欢迎 ---- */
.welcome-message {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  text-align: center;
  gap: 12px;
  color: var(--text-secondary);
}

.welcome-message h2 {
  color: var(--text-primary);
  font-size: 22px;
}

.welcome-message p {
  max-width: 480px;
  line-height: 1.6;
}

.quick-questions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
  justify-content: center;
}

.quick-tag {
  cursor: pointer;
  transition: all 0.2s;
  background: var(--bg-tertiary) !important;
  border-color: var(--border-color) !important;
  color: var(--text-primary) !important;
}

.quick-tag:hover {
  border-color: var(--accent-color) !important;
  color: var(--accent-color) !important;
}

/* ---- 单条消息 ---- */
.message-item {
  display: flex;
  gap: 12px;
  margin-bottom: 20px;
  max-width: 800px;
}

.message-item.user {
  margin-left: auto;
  flex-direction: row-reverse;
}

.message-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.message-item.user .message-avatar {
  background: var(--bg-chat-user);
  color: #fff;
}

.message-item.assistant .message-avatar {
  background: var(--bg-tertiary);
  color: var(--accent-color);
}

.message-content {
  max-width: calc(100% - 50px);
}

.message-role {
  font-size: 12px;
  color: var(--text-secondary);
  margin-bottom: 4px;
}

.message-item.user .message-role {
  text-align: right;
}

.message-text {
  padding: 12px 16px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.6;
}

.message-item.user .message-text {
  background: var(--bg-chat-user);
  color: #fff;
  border-top-right-radius: 4px;
}

.message-item.assistant .message-text {
  background: var(--bg-chat-bot);
  border: 1px solid var(--border-color);
  border-top-left-radius: 4px;
}

/* ---- 置信度标签 ---- */
.confidence-tag {
  margin-left: 8px;
  font-size: 11px;
  vertical-align: middle;
}

.latency-tag {
  margin-left: 8px;
  font-size: 11px;
  vertical-align: middle;
  color: var(--text-secondary);
}

/* ---- 流式状态指示器 ---- */
.stream-status {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--bg-tertiary);
  border-radius: 8px;
  border: 1px dashed var(--border-color);
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent-color);
  animation: pulse 1.2s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 0.4; transform: scale(0.8); }
  50% { opacity: 1; transform: scale(1.2); }
}

/* ---- Agent 推理步骤（时间线） ---- */
.agent-steps {
  margin-bottom: 8px;
}

.agent-timeline {
  display: flex;
  flex-direction: column;
  padding-left: 2px;
}

.timeline-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 3px 0;
  position: relative;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary);
}

/* 连接线：除最后一个外都画 */
.timeline-item:not(:last-child)::before {
  content: '';
  position: absolute;
  left: 4px;
  top: 16px;
  bottom: -3px;
  width: 1px;
  background: var(--border-color);
}

/* 圆点 */
.timeline-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex-shrink: 0;
  margin-top: 3px;
  background: var(--border-color);
  position: relative;
  z-index: 1;
}

.timeline-dot.tool_call {
  background: var(--warning-color);
}

.timeline-dot.tool_result {
  background: var(--success-color);
}

.timeline-dot.thought {
  background: var(--accent-color);
}

/* 脉冲圆点（进行中） */
.timeline-dot-pulse {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex-shrink: 0;
  margin-top: 3px;
  background: var(--accent-color);
  position: relative;
  z-index: 1;
  animation: pulse 1.2s ease-in-out infinite;
}

.timeline-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-text.dim {
  opacity: 0.6;
}

/* tool_result 用更淡的颜色 */
.timeline-item.tool_result .timeline-text {
  opacity: 0.7;
}

/* 折叠头部 */
.agent-collapse-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-secondary);
}

.agent-collapse-icon {
  font-size: 13px;
}

/* 折叠面板样式覆盖 */
.agent-steps :deep(.el-collapse) {
  border: none;
}

.agent-steps :deep(.el-collapse-item__header) {
  background: transparent;
  border: 1px dashed var(--border-color);
  border-radius: 8px;
  padding: 0 12px;
  height: 32px;
  font-size: 12px;
  color: var(--text-secondary);
}

.agent-steps :deep(.el-collapse-item__wrap) {
  background: transparent;
  border: none;
}

.agent-steps :deep(.el-collapse-item__content) {
  padding: 8px 4px 4px;
}

/* ---- CoT 思考过程 ---- */
.message-reasoning {
  margin-bottom: 8px;
}

/* 流式阶段：始终展开的思考框 */
.reasoning-box {
  border: 1px dashed var(--border-color);
  border-radius: 8px;
  overflow: hidden;
}

.reasoning-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  font-size: 13px;
  color: var(--text-secondary);
}

/* 完成后：可折叠 */
.message-reasoning :deep(.el-collapse) {
  border: none;
}

.message-reasoning :deep(.el-collapse-item__header) {
  background: transparent;
  border: 1px dashed var(--border-color);
  border-radius: 8px;
  padding: 0 12px;
  height: 36px;
  font-size: 13px;
  color: var(--text-secondary);
}

.message-reasoning :deep(.el-collapse-item__wrap) {
  background: transparent;
  border: none;
}

.message-reasoning :deep(.el-collapse-item__content) {
  padding: 8px 0;
}

.reasoning-content {
  background: var(--bg-tertiary);
  border-radius: 0 0 8px 8px;
  padding: 12px 14px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-secondary);
  border-left: 3px solid var(--accent-color);
}

.reasoning-content :deep(p) {
  margin: 4px 0;
}

/* ---- 打字光标 ---- */
.typing-cursor {
  display: inline-block;
  animation: blink 0.7s step-end infinite;
  color: var(--accent-color);
  font-weight: bold;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

/* ---- Markdown 渲染修复 ---- */
.message-text.markdown-body :deep(p:first-child) {
  margin-top: 0;
}

.message-text.markdown-body :deep(p:last-child) {
  margin-bottom: 0;
}

.message-text.markdown-body :deep(ul),
.message-text.markdown-body :deep(ol) {
  padding-left: 1.5em;
  margin: 6px 0;
}

.message-text.markdown-body :deep(li) {
  margin: 2px 0;
}

.message-text.markdown-body :deep(code) {
  background: var(--bg-tertiary);
  padding: 2px 5px;
  border-radius: 3px;
  font-size: 0.9em;
}

.message-text.markdown-body :deep(pre) {
  background: var(--bg-tertiary);
  padding: 12px;
  border-radius: 6px;
  overflow-x: auto;
  margin: 8px 0;
}

.message-text.markdown-body :deep(pre code) {
  background: none;
  padding: 0;
}

/* ---- 引用来源 ---- */
.message-sources {
  margin-top: 8px;
}

.message-sources :deep(.el-collapse) {
  border: none;
}

.message-sources :deep(.el-collapse-item__header) {
  background: transparent;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 0 12px;
  height: 36px;
  font-size: 13px;
  color: var(--text-secondary);
}

.message-sources :deep(.el-collapse-item__wrap) {
  background: transparent;
  border: none;
}

.message-sources :deep(.el-collapse-item__content) {
  padding: 8px 0;
}

.source-item {
  background: var(--bg-tertiary);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 6px;
  font-size: 13px;
}

.source-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.source-page {
  font-size: 12px;
  color: var(--text-secondary);
}

.source-content {
  color: var(--text-secondary);
  line-height: 1.5;
}

/* ---- 输入区 ---- */
.chat-input-area {
  padding: 16px 24px;
  border-top: 1px solid var(--border-color);
  background: var(--bg-secondary);
}

.input-wrapper {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}

.input-wrapper :deep(.el-textarea__inner) {
  background: var(--bg-tertiary) !important;
  border-color: var(--border-color) !important;
  color: var(--text-primary) !important;
  border-radius: 12px;
  padding: 10px 14px;
  font-size: 14px;
  resize: none;
}

.input-wrapper :deep(.el-textarea__inner:focus) {
  border-color: var(--accent-color) !important;
}

.attach-btn {
  flex-shrink: 0;
  color: var(--text-secondary) !important;
  font-size: 18px;
}

.attach-btn:hover {
  color: var(--accent-color) !important;
}

.send-btn {
  width: 40px;
  height: 40px;
  flex-shrink: 0;
}

.input-hint {
  font-size: 12px;
  color: var(--text-secondary);
  margin-top: 6px;
  padding-left: 4px;
}

.profile-hints {
  margin-top: 8px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.hint-label {
  font-size: 12px;
  color: var(--text-secondary);
}

/* ---- 画像冲突确认卡片 ---- */
.conflict-card {
  background: var(--bg-tertiary);
  border: 1px solid #e6a23c;
  border-radius: 10px;
  padding: 16px;
  margin-bottom: 12px;
}

.conflict-card-header {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 14px;
}

.conflict-icon {
  font-size: 16px;
}

.conflict-field {
  margin-bottom: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border-color);
}

.conflict-field:last-of-type {
  margin-bottom: 8px;
  padding-bottom: 0;
  border-bottom: none;
}

.conflict-field-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--accent-color);
  margin-bottom: 8px;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.conflict-options {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.conflict-option {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.15s ease;
  border: 1px solid transparent;
  font-size: 13px;
  color: var(--text-secondary);
}

.conflict-option:hover {
  background: rgba(88, 166, 255, 0.06);
}

.conflict-option.active {
  background: rgba(88, 166, 255, 0.1);
  border-color: var(--accent-color);
  color: var(--text-primary);
}

.option-radio {
  color: var(--accent-color);
  font-size: 14px;
  width: 16px;
  text-align: center;
  flex-shrink: 0;
}

.option-label {
  flex-shrink: 0;
  min-width: 56px;
}

.option-value {
  font-weight: 600;
  color: var(--text-primary);
}

.option-source {
  font-size: 11px;
  color: var(--text-secondary);
  opacity: 0.7;
  margin-left: auto;
}

.conflict-auto-note {
  font-size: 12px;
  color: #67c23a;
  margin: 8px 0;
}

.conflict-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.conflict-resolved {
  background: rgba(103, 194, 58, 0.1);
  border: 1px solid rgba(103, 194, 58, 0.3);
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 13px;
  color: #67c23a;
  margin-bottom: 8px;
}
</style>
