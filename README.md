# UM Chatbot — 留学申请智能顾问 Agent

面向马来亚大学（University of Malaya）留学申请场景的全栈智能 Agent 系统。基于 **LangGraph ReAct** 架构，LLM 通过 Function Calling 自主决策调度工具，结合 RAG 检索、用户画像、简历解析与长期记忆，为用户提供个性化的留学咨询服务。

---

## 系统架构

```
┌──────────────────────────────────────────────────────┐
│                    Frontend（Vue 3）                   │
│     User 端：聊天 + 画像管理    Admin 端：知识库管理    │
├──────────────────────────────────────────────────────┤
│                  Agent Core（LangGraph）                │
│                                                        │
│    User Message                                        │
│        ↓                                               │
│    LLM + Function Calling ←───┐                       │
│        ↓                       │                       │
│    ┌─ call_tool ──→ Tool Result ┘                     │
│    │                                                   │
│    └─ final_answer ──→ SSE Stream                     │
│                                                        │
│    State: PyMySQLSaver Checkpointer                   │
│    Safety: max_steps / timeout / tool_whitelist        │
├──────────────────────────────────────────────────────┤
│                      Tool 层                           │
│                                                        │
│    search_knowledge_base    get_user_profile           │
│    update_user_profile      parse_resume               │
│    manage_memory            search_memory              │
├──────────────────────────────────────────────────────┤
│                   Knowledge 层                         │
│                                                        │
│    Weaviate Cloud（向量 + BM25）   MySQL（画像/会话）    │
└──────────────────────────────────────────────────────┘
```

---

## 核心技术

### 1. ReAct Agent（LangGraph）

- 使用 `create_react_agent` 构建 ReAct 循环，LLM 在每一步 Reason → Act，通过 Function Calling 动态选择工具
- 6 个标准化 Tool：知识检索、画像读取/更新、简历解析、长期记忆管理/搜索
- System Prompt 定义角色、工具调用策略与行为约束，引导 Agent 在检索、追问、画像引用之间做出合理决策
- 安全边界：`max_steps=10`、`timeout=120s`、工具白名单

### 2. 三层记忆体系

| 层级 | 实现 | 职责 |
|------|------|------|
| 短期对话状态 | PyMySQLSaver（LangGraph Checkpointer） | 持久化 Agent 状态，支持同一会话多次请求间的状态恢复 |
| 上下文窗口 | `trim_messages` | 按 token 上限裁剪历史消息，防止溢出 |
| 跨会话长期记忆 | Weaviate 语义向量存储 | 持久化用户偏好与非结构化洞察，每轮对话前自动语义检索并注入 prompt |

- 长期记忆支持 CRUD 操作、访问计数追踪、TTL 自动清理过期记忆、per-user 容量上限

### 3. 混合检索引擎

- **双路召回**：Vector Search（Weaviate 向量相似度） + BM25 全文检索，并行执行
- **RRF 融合**：Reciprocal Rank Fusion 合并两路结果，可配置 alpha 权重
- **Reranker 重排序**：支持本地 HTTP Reranker（如 bge-reranker-v2-m3）和 LLM Reranker，可两阶段级联使用
- **Parent-Child 分块**：child 小块（500 token）向量化用于精准检索，parent 大块（2000 token）存入 MySQL 供上下文回溯
- **标签化过滤**：支持按 `faculty` / `programme` / `scope` / `doc_type` 过滤检索，无结果时自动回退全量搜索
- 检索模式可配置切换：`vector`（纯向量）/ `hybrid`（混合）

### 4. 知识库智能标签

文档入库时自动为每个 chunk 打标签，分两层以节省 token：

1. **文档级标签**（调用 1 次 LLM）：取前几个 chunk 推断 `faculty`、`programme`、`doc_type`
2. **Chunk 级标签**（按 batch 调用）：逐批为每个 chunk 分配 `scope`（admission / fees / curriculum / scholarship 等）

标签使用 LLM Structured Output（Pydantic schema）提取，结合枚举归一化确保一致性。管理员上传时可手动指定 `faculty` / `programme`，跳过文档级推断。

### 5. Human-in-the-Loop

基于 LangGraph `interrupt()` / `Command(resume=)` 实现标准 HITL 流程：

- **画像更新冲突检测**：当 Agent 调用 `update_user_profile` 或 `parse_resume` 时，自动对比新旧值
- 无冲突字段直接保存，冲突字段触发 `interrupt()` 暂停图执行
- 前端收到 `profile_conflict` SSE 事件后弹出确认卡片，用户选择后通过 `Command(resume=user_choice)` 恢复执行
- 支持用户忽略冲突直接继续对话，系统自动取消未处理的 interrupt

### 6. SSE 流式输出

采用**线程 + 队列**架构：Agent 在后台线程执行，主线程从队列消费事件并 yield SSE：

```
event: thought       → Agent 思考过程
event: tool_call     → 工具调用（名称 + 参数）
event: tool_result   → 工具返回摘要
event: answer        → 最终回答（流式分块）
event: meta          → 引用来源、使用工具、步数等元信息
event: profile_conflict → 画像冲突确认请求
event: heartbeat     → 心跳保活
event: done          → 结束
```

内置心跳机制：工具执行期间每 5 秒发送 heartbeat，防止代理层/浏览器断连。

### 7. 用户画像与简历解析

- 简历上传（PDF）→ LLM 结构化抽取 → 自动与已有画像 diff → 新字段自动追加 / 冲突字段等待确认
- 画像支持多维字段：基础信息、学历、GPA、语言成绩（IELTS/TOEFL/PTE 等）、申请目标
- 语言成绩别名自动归一化：Agent 传入 `{"ielts": 6.5}` → 系统自动写入 `language_tests` 数组
- 画像版本历史（ProfileVersion）：每次更新自动留存快照

---

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | Vue 3、Vite、Element Plus、Axios、Markdown-It |
| 后端 | Django、Django REST Framework |
| Agent 框架 | LangGraph、LangChain、LangGraph Checkpoint（MySQL） |
| 模型服务 | OpenAI 兼容接口（当前接入 Qwen） |
| 向量数据库 | Weaviate Cloud（向量检索 + BM25） |
| 关系数据库 | MySQL（Agent 状态 + 业务数据） |
| 本地模型 | 支持本地 Embedding（bge-m3）+ 本地 Reranker（bge-reranker-v2-m3）HTTP 服务 |

---

## 项目结构

```
um-chatbot/
├── frontend/                      # Vue 3 + Vite 前端
│   └── src/
│       ├── components/
│       │   ├── ChatPanel.vue      # 聊天主面板（SSE 消费 + Agent 步骤展示）
│       │   ├── ProfileUpload.vue  # 简历上传 + 画像编辑
│       │   ├── FileUpload.vue     # 管理员知识库文档上传
│       │   └── AdminKnowledge*.vue # 管理员知识库管理
│       └── api/index.js           # API 层
├── um_application_chatbot/        # Django 后端
│   ├── agent/                     # Agent Core 层
│   │   ├── core.py                # AgentRunner（ReAct 循环 + SSE 流式）
│   │   ├── prompt.py              # System Prompt
│   │   ├── memory_store.py        # Weaviate 长期记忆存储
│   │   └── tools/                 # 标准化 Tool 集合
│   │       ├── search.py          # 知识库检索
│   │       ├── profile.py         # 画像读写 + 冲突检测
│   │       ├── resume.py          # 简历解析 + diff 应用
│   │       └── memory.py          # 长期记忆 CRUD + 搜索
│   ├── chat_api/                  # 业务 API
│   │   ├── views.py               # REST 端点（聊天/上传/画像/认证）
│   │   ├── models.py              # 数据模型
│   │   └── serializers.py         # DRF 序列化器
│   ├── rag_engine/                # RAG 引擎
│   │   ├── config.py              # 全局 RAG 配置（env 驱动）
│   │   ├── vector_store/
│   │   │   └── retriever.py       # 混合检索 + Reranker + Parent-Child 回溯
│   │   └── data_pipeline/
│   │       ├── loaders.py         # PDF 文档加载
│   │       ├── splitters.py       # 文本分块（单层 + Parent-Child）
│   │       └── tagger.py          # 入库自动标签（LLM Structured Output）
│   └── core_server/               # Django 配置
└── docker-compose.yml
```

---

## 快速启动

### Python 环境（Conda，推荐环境名 `chatbot`）

在项目根目录：

```bash
conda env create -f environment.yml   # 创建名为 chatbot 的环境并安装依赖
conda activate chatbot
```

若已有环境需改名，可新建：`conda create -n chatbot --clone 旧环境名` 后删除旧环境。

### 后端

```bash
cd um_application_chatbot
cp env.example env     # 配置环境变量
python manage.py migrate
python manage.py runserver 7100
```

### 前端

```bash
cd frontend
npm install
npm run dev
```

- 后端默认地址：`http://127.0.0.1:7100`
- 前端默认地址：`http://127.0.0.1:5173`

---

## 环境变量

位于 `um_application_chatbot/env`（参考 `env.example`）：

| 变量 | 说明 |
|------|------|
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `LLM_MODEL_NAME` | LLM 服务配置 |
| `WEAVIATE_URL` / `WEAVIATE_API_KEY` | Weaviate Cloud 连接 |
| `RETRIEVAL_MODE` | 检索模式：`vector` 或 `hybrid` |
| `PARENT_CHILD_ENABLED` | 是否启用 Parent-Child 分块 |
| `RERANKER_ENABLED` / `RERANKER_API_BASE` | 本地 Reranker 服务 |
| `EMBEDDING_API_BASE` / `EMBEDDING_MODEL` | 本地 Embedding 服务 |
| `AGENT_MAX_STEPS` / `AGENT_TIMEOUT_SECONDS` | Agent 安全边界 |
| `ADMIN_INVITE_CODE` | 管理员注册邀请码 |

本地 Embedding / Reranker 模型部署说明见 [docs/local_models.md](docs/local_models.md)。

---

## 主要 API

| 方法 | 端点 | 说明 |
|------|------|------|
| POST | `/api/auth/register` | 注册（支持 admin 邀请码） |
| POST | `/api/auth/login` | 登录（返回 Token） |
| POST | `/api/chat` | 聊天问答（SSE 流式） |
| POST | `/api/chat/resume` | 恢复被 interrupt 暂停的对话 |
| POST | `/api/upload` | 管理员上传知识库文档 |
| POST | `/api/profile/upload` | 用户上传简历 |
| GET | `/api/profile/me` | 获取当前用户画像 |
| PUT | `/api/profile/me` | 手动更新用户画像 |
