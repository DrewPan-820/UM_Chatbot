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

          <!-- 流式状态指示器 -->
          <div v-if="msg.isStreaming && msg.status" class="stream-status">
            <span class="status-dot"></span>
            <span>{{ msg.status }}</span>
          </div>

          <!-- CoT 思考过程：流式时展开显示，完成后可折叠 -->
          <div v-if="msg.reasoning" class="message-reasoning">
            <!-- 流式阶段：始终展开 -->
            <div v-if="msg.isStreaming" class="reasoning-box">
              <div class="reasoning-header">
                <el-icon><MagicStick /></el-icon>
                <span>💭 思考过程</span>
              </div>
              <div class="reasoning-content" v-html="renderMarkdown(msg.reasoning)"></div>
            </div>
            <!-- 完成后：可折叠 -->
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
        按 Enter 发送，Shift + Enter 换行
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
import { computed, ref, nextTick } from 'vue'
import { Promotion } from '@element-plus/icons-vue'
import { sendMessageStream } from '../api/index.js'
import MarkdownIt from 'markdown-it'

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
const messagesContainer = ref(null)
const sessionId = ref('')

const quickQuestions = [
  '申请需要准备哪些材料？',
  '录取要求是什么？',
  '申请截止日期是什么时候？',
]

const displayedQuickQuestions = computed(() => {
  const merged = [...quickQuestions, ...props.profileFollowUps]
  return [...new Set(merged)].slice(0, 8)
})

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

function handleQuickQuestion(q) {
  inputText.value = q
  handleSend()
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
    reasoningActive: ['reasoning'], // el-collapse 展开状态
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
      // ---- 阶段状态 ----
      status: (data) => {
        msg.status = data.message
        scrollToBottom()
      },
      // ---- CoT 思考过程 ----
      reasoning: (data) => {
        msg.reasoning = data.content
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
        if (data.session_id) {
          sessionId.value = data.session_id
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
    msg.content = '⚠️ 请求失败，请检查后端服务是否运行。'
  } finally {
    msg.isStreaming = false
    msg.isTyping = false
    loading.value = false
    await scrollToBottom()
  }
}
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
</style>
