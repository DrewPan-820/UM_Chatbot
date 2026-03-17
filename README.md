# UM Chatbot

一个面向留学申请场景的全栈智能问答系统，包含：
- **用户端**：上传个人简历/材料，自动构建用户画像，发起咨询问答；
- **管理端**：上传知识库文档，维护问答底层语料；
- **后端 RAG 引擎**：基于 LangGraph 的 Agentic RAG（V2），支持流式输出、引用来源、重排序与用户画像增强回答。

---

## 1. 项目结构

```text
um-chatbot/
├─ frontend/                  # Vue3 + Vite 前端
├─ um_application_chatbox/    # Django 后端
│  ├─ chat_api/               # 业务 API（认证、聊天、画像）
│  ├─ rag_engine/             # RAG 引擎（LangGraph 工作流）
│  ├─ core_server/            # Django 配置
│  └─ manage.py
└─ RAG-Challenge-2/           # 参考项目（学习用）
```

---

## 2. 核心能力

- **认证与权限**
  - 注册 / 登录 / 退出登录（Token 认证）
  - admin / user 角色分离

- **知识库管理（管理员）**
  - 文档上传、切分、向量化入库（Weaviate）

- **用户画像构建（用户）**
  - 上传简历文件后触发解析任务
  - 解析结果自动入库到用户画像与版本历史
  - 支持画像编辑（含多段教育/工作/语言信息）

- **聊天问答（RAG V2）**
  - SSE 流式输出（思考过程 + 回答）
  - 引用文档来源展示
  - LLM 重排序（Reranker）
  - 结合用户画像进行个性化回答

---

## 3. 技术栈

- **前端**：Vue 3、Vite、Element Plus、Axios、Markdown-It
- **后端**：Django、Django REST Framework、LangChain、LangGraph
- **模型服务**：OpenAI 兼容接口（当前接入 Qwen）
- **向量数据库**：Weaviate Cloud
- **数据存储**：SQLite（开发环境）

---

## 4. 快速启动

### 4.1 后端

```bash
cd /Users/panderu/Project/llm/um-chatbot/um_application_chatbox
/opt/anaconda3/envs/um-chatbox/bin/python manage.py runserver 7100
```

后端默认地址：`http://127.0.0.1:7100`

### 4.2 前端

```bash
cd /Users/panderu/Project/llm/um-chatbot/frontend
npm install
npm run dev
```

前端默认地址：`http://127.0.0.1:5173`

---

## 5. 关键环境变量（后端）

位于 `um_application_chatbox/env`：

- `OPENAI_API_KEY`
- `OPENAI_BASE_URL`
- `LLM_MODEL_NAME`
- `WEAVIATE_URL`
- `WEAVIATE_API_KEY`
- `PROFILE_PARSE_TIMEOUT_SECONDS`
- `ADMIN_INVITE_CODE`

> 建议：生产环境请使用安全的密钥管理，不要将真实密钥提交到公开仓库。

---

## 6. 主要 API（节选）

- `POST /api/auth/register`：注册
- `POST /api/auth/login`：登录
- `POST /api/chat`：聊天问答（SSE）
- `POST /api/upload`：管理员上传知识库文档
- `POST /api/profile/upload`：用户上传简历
- `POST /api/profile/parse/{job_id}`：解析简历并生成画像
- `GET /api/profile/me`：获取当前用户画像
- `PUT /api/profile/me`：手动更新用户画像

---

## 7. 当前版本说明

- 已移除 V1 Naive RAG，当前默认使用 **V2 Agentic RAG**
- 简历解析当前为 **LLM-only** 流程（失败会返回错误，不走规则兜底）
- 前端已支持“重新解析中禁用编辑按钮”以避免并发操作冲突

---

## 8. 后续可扩展方向

- 接入 OCR（低质量 PDF/图片场景）并做智能切换
- 本地化 reranker 模型（降低 token 成本）
- Function Calling + MCP + Agent Skills 的工具化编排
- 标签化知识库与混合检索（BM25 + Vector）

