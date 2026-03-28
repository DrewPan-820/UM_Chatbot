# UM Chatbot V3 迭代总计划（Agent-First Architecture）

## 0. 项目目标与边界

### 目标

构建一个**真正的留学问答 Agent 系统**，核心特征：

1. **LLM 自主决策**：通过 Function Calling 在运行时动态选择工具，而非固定 DAG
2. **多轮有状态对话**：服务端持久化 Agent 状态，支持跨请求的多步推理
3. **工具化能力体系**：检索、画像、OCR 等能力均以标准 Tool 接入，Agent 按需调用
4. **可复用 Skill 子图**：复杂业务流程封装为 LangGraph 子图，Agent 可组合调用
5. **知识库智能治理**：标签化入库 + 混合检索 + Rerank 持续优化召回质量

### 本阶段明确不做

- 暂不做 Web Search
- 暂不做时间线规划 Agent
- 暂不做外部 MCP Server（工具先内置，接口预留 MCP 兼容）

---

## 1. 当前已完成盘点

> 以下模块已在 V2 中实现，后续阶段基于此改造。

| 模块 | 状态 | 说明 |
|------|------|------|
| 日志 & request_id | ✅ 已完成 | middleware 分配 request_id，chat/upload/profile 全链路耗时日志 |
| 后端 RBAC 权限 | ✅ 已完成 | admin/user 角色，admin API 403 保护 |
| 用户认证体系 | ✅ 已完成 | 注册/登录/登出/Token，admin 邀请码 |
| RAG Pipeline | ✅ 已完成 | LangGraph: analyze_query → retrieve → rerank → generate，含 query rewrite |
| SSE 流式输出 | ✅ 已完成 | status → reasoning → answer → meta → done 事件流 |
| 简历上传→解析→画像 | ✅ 已完成 | upload → PDF extract → LLM extraction → auto save + confirm → version |
| 数据模型 | ✅ 已完成 | ResumeParseJob / UserProfile / ProfileVersion |
| 知识库文档上传 | ✅ 已完成 | Admin PDF → split → Weaviate 入库 |
| 前端 SPA | ✅ 已完成 | Vue + Element Plus，角色切换显隐 |
| 配置外置 | ⚠️ 部分完成 | RAG 参数已外置 env，LOG_LEVEL / TAG_CONFIDENCE 待补 |

---

## 2. 总体架构（Agent-First 四层）

```
┌──────────────────────────────────────────────────┐
│                   Frontend 层                      │
│   User 端：聊天 + 画像    Admin 端：知识库 + 审核   │
├──────────────────────────────────────────────────┤
│              Agent Core 层（核心）                   │
│                                                    │
│   ┌─────────────────────────────────────┐         │
│   │         ReAct Loop (LangGraph)       │         │
│   │                                      │         │
│   │   User Message                       │         │
│   │       ↓                              │         │
│   │   LLM + FC Decision ←──┐            │         │
│   │       ↓                  │            │         │
│   │   ┌─ call_tool ──→ Tool Result ──┘   │         │
│   │   │                                  │         │
│   │   └─ final_answer ──→ SSE Stream     │         │
│   └─────────────────────────────────────┘         │
│                                                    │
│   State: Checkpointer (SQLite/Postgres)           │
│   Safety: max_steps / tool_whitelist / timeout     │
├──────────────────────────────────────────────────┤
│                  Tool 层                            │
│                                                    │
│   search_knowledge_base    get_user_profile        │
│   update_user_profile      parse_resume            │
│   compare_programs         get_admission_info      │
│                                                    │
│   (每个 Tool = @tool 装饰器 + Pydantic schema)     │
├──────────────────────────────────────────────────┤
│                Knowledge 层                         │
│                                                    │
│   Weaviate (向量) + BM25 索引 + 标签 metadata      │
│   MySQL (用户画像 / 版本 / 解析任务)                │
└──────────────────────────────────────────────────┘
```

### 2.1 Agent Core 层

- **ReAct Loop**：LLM 在每一步 Reason（思考）→ Act（调工具或回答），循环直到得出最终答案
- **Function Calling**：通过 OpenAI-compatible FC 接口，LLM 输出结构化 tool_call
- **Checkpointer**：LangGraph 内置的 state 持久化，支持多轮对话中 Agent 状态跨请求保持
- **Skill 子图**：复杂多步流程封装为 LangGraph 子图，Agent 可作为一个 tool 调用整个 Skill

### 2.2 Tool 层

每个 Tool 必须满足：
- 有明确的 Pydantic input/output schema
- 有 docstring 描述（供 LLM 理解何时使用）
- 注册到 Tool Registry（白名单）
- 有超时保护和错误处理

### 2.3 Knowledge 层

- 向量库：Weaviate（现有）
- 全文索引：BM25（新增）
- 标签体系：chunk 级 metadata（新增）
- 用户数据：MySQL/SQLite（现有）

---

## 3. 迭代路线（重新排序）

### 阶段 A：Agent Core 骨架（最高优先，1~2 周）

> 这是整个系统从「固定 Pipeline」变成「真正 Agent」的关键一步。

#### A1. Tool 定义与注册

将现有能力包装为标准 Tool：

```python
# tools/search.py
@tool
def search_knowledge_base(query: str, top_k: int = 5) -> list[dict]:
    """从留学知识库中检索与 query 相关的文档片段。
    适用于回答关于 UM 大学项目、录取要求、学费、课程等事实性问题。"""

# tools/profile.py
@tool
def get_user_profile() -> dict:
    """获取当前用户的画像信息（学历、GPA、语言成绩、目标等）。
    当需要根据用户背景给出个性化建议时调用。"""

@tool
def update_user_profile(fields: dict) -> dict:
    """更新当前用户画像的指定字段。
    当用户在对话中补充了个人信息时调用。"""

# tools/resume.py
@tool
def parse_resume(job_id: str) -> dict:
    """解析用户上传的简历文件，返回结构化画像草稿。
    当用户上传简历后需要提取信息时调用。"""
```

首批 Tool 清单：

| Tool 名称 | 用途 | 数据源 |
|-----------|------|--------|
| `search_knowledge_base` | 知识库检索 | Weaviate |
| `get_user_profile` | 读取用户画像 | MySQL |
| `update_user_profile` | 更新用户画像字段 | MySQL |
| `parse_resume` | 解析已上传简历 | 文件系统 + LLM |

#### A2. ReAct Agent Loop（替换固定 DAG）

用 LangGraph 构建 Agent，核心伪代码：

```python
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.sqlite import SqliteSaver

checkpointer = SqliteSaver.from_conn_string("checkpoints.db")

agent = create_react_agent(
    model=llm_with_fc,          # 支持 FC 的 ChatModel
    tools=[                      # Tool 白名单
        search_knowledge_base,
        get_user_profile,
        update_user_profile,
        parse_resume,
    ],
    checkpointer=checkpointer,  # 多轮状态持久化
)
```

关键设计点：
- `thread_id` = 前端传入的 `session_id`，同一会话复用 Agent 状态
- System Prompt 明确角色定位和工具使用策略（何时搜索、何时追问、何时引用画像）
- 保留 SSE 流式输出：Agent 每一步的 thought/tool_call/tool_result/answer 都推送给前端

#### A3. System Prompt 设计

```
你是 UM（马来亚大学）留学申请顾问 Agent。

你的工作方式：
1. 先理解用户问题，判断是否需要查询知识库或用户画像
2. 需要事实信息时，调用 search_knowledge_base 工具检索
3. 需要了解用户背景时，调用 get_user_profile 工具
4. 用户在对话中补充了个人信息时，调用 update_user_profile 存储
5. 基于检索结果和用户画像，给出个性化、有引用的回答

原则：
- 不确定的信息一定要先查再答，不要编造
- 回答时引用信息来源
- 如果检索不到相关信息，坦诚告知
- 如果用户画像缺失关键字段，在回答后自然地追问
```

#### A4. SSE 流式协议升级

在当前 SSE 事件基础上增加 Agent 行为事件：

```
event: thought     → {"content": "用户在问录取要求，我需要先查知识库..."}
event: tool_call   → {"tool": "search_knowledge_base", "args": {"query": "CS master admission"}}
event: tool_result → {"tool": "search_knowledge_base", "result_preview": "找到 5 条相关文档"}
event: answer      → {"content": "根据知识库信息，UM CS 硕士..."}  (可分 chunk 流式)
event: meta        → {"confidence": 0.85, "sources": [...], "tools_used": [...]}
event: done        → {}
```

#### A5. 服务端会话状态

- 使用 LangGraph Checkpointer 持久化 Agent 状态
- `thread_id` = `session_id`（前端生成并传入）
- 存储内容：对话历史、中间 tool 调用结果、用户画像快照
- 清理策略：超过 24h 无活动的 session 自动清理

#### A6. 安全边界

| 约束 | 值 | 说明 |
|------|---|------|
| `max_steps` | 10 | 单次请求最多 10 步 tool 调用 |
| `timeout` | 60s | 单次请求总超时 |
| `tool_whitelist` | 见 A1 | 仅允许注册的 tool |
| `max_tokens_per_turn` | 4096 | 单次回答 token 上限 |
| `tool_error_retry` | 1 | tool 调用失败重试 1 次 |

#### A7. 验收标准

- [ ] LLM 能根据问题类型自主决定是否调用 `search_knowledge_base`
- [ ] LLM 能在需要时主动调用 `get_user_profile` 获取画像用于个性化回答
- [ ] 用户在对话中说"我 GPA 是 3.5"，Agent 自动调 `update_user_profile` 更新
- [ ] 同一 `session_id` 多次请求，Agent 能记住之前的对话和工具调用结果
- [ ] SSE 流式输出包含 thought/tool_call/tool_result/answer 完整事件链
- [ ] 单次请求超过 max_steps 时优雅降级（给出已有信息的回答）

---

### 阶段 B：Skill 子图封装（1 周）

> 将复杂多步业务流程封装为可复用的 LangGraph 子图，Agent 可将其作为高阶 Tool 调用。

#### B1. resume_intake_skill（简历录入子图）

```
START → 检查是否有待解析的 job
  ├─ 有 → 调用 parse_resume → 返回画像草稿 → 提示用户确认
  └─ 无 → 提示用户先上传简历
```

封装后对外暴露为一个 Tool：

```python
@tool
def resume_intake(job_id: str) -> dict:
    """执行完整的简历解析与画像构建流程。
    包括：解析简历 → 提取画像 → 标注缺失字段 → 返回结果供用户确认。"""
```

#### B2. profile_completion_skill（画像补全子图）

```
START → get_user_profile → 检查 missing_fields
  ├─ 有缺失 → 生成追问话术 → 等待用户回复 → update_user_profile → 循环
  └─ 无缺失 → 返回完整画像
```

#### B3. knowledge_qa_skill（知识问答子图）

```
START → search_knowledge_base → 检查结果质量
  ├─ 质量足够 → 生成回答
  ├─ 质量不够 → rewrite_query → 重新检索（最多 2 次）
  └─ 完全无结果 → 返回"暂无相关信息"
```

这个 Skill 实际上是对当前 V2 RAG Pipeline 的保留和封装。

#### B4. 验收标准

- [ ] Agent 对"帮我解析简历"类请求，自动调用 `resume_intake` skill
- [ ] Agent 发现画像缺少关键字段时，自动启动 `profile_completion` 追问
- [ ] 事实性问题走 `knowledge_qa` skill，保持检索+重写+rerank 质量

---

### 阶段 C：知识库标签化入库（1~2 周）

> 让知识库从「无标签 dump」升级为「结构化标签 + 质量管控」。

#### C1. 标签体系（最小可用）

| 标签维度 | 枚举值 | 说明 |
|---------|--------|------|
| `scope` | university / faculty / program | 信息粒度 |
| `faculty` | computing / engineering / science / arts / ... | 学院 |
| `program` | master_cs / master_ai / master_se / ... | 具体项目 |
| `doc_type` | admission / tuition / curriculum / deadline / faq / scholarship | 文档类型 |

#### C2. Ingestion Pipeline 升级

```
Admin 上传 PDF
    ↓
  解析 → 切分 chunks
    ↓
  LLM 为每个 chunk 提议标签 + 置信度
    ↓
  规则归一化（映射到标准枚举）
    ↓
  置信度判断：
    ├─ >= 0.8 → 自动通过，写入 Weaviate metadata
    ├─ 0.5~0.8 → 标记 pending_review，写入但标记
    └─ < 0.5 → 仅存入 fallback 池
    ↓
  Admin 审核台：查看低置信标签，修正后生效
```

#### C3. Weaviate metadata 结构

```json
{
  "text": "chunk 原文",
  "scope": "program",
  "faculty": "computing",
  "program": "master_cs",
  "doc_type": "admission",
  "tag_confidence": 0.92,
  "tag_status": "approved",
  "source_file": "cs_admission_2025.pdf"
}
```

#### C4. 验收标准

- [ ] 新文档入库后每个 chunk 都有标准化标签
- [ ] 置信度 < 0.8 的标签出现在 Admin 审核队列
- [ ] Admin 可修正标签并重新生效

---

### 阶段 D：混合检索 + Rerank 升级（1~2 周）

> 基于 C 阶段的标签，实现 Tag 过滤 + BM25 + Vector 混合检索。

#### D1. 检索链路

```
query
  ↓
Agent 调用 search_knowledge_base(query, filters={...})
  ↓
Tag Router：LLM/规则 从 query 推断 tag filter（scope, faculty, program, doc_type）
  ↓
并行召回：
  ├─ Vector Search (Weaviate, filtered, k=30)
  └─ BM25 Search (filtered, k=30)
  ↓
RRF 融合（Reciprocal Rank Fusion）→ top 30
  ↓
Rerank (LLM/本地模型) → top 5
  ↓
返回给 Agent
```

#### D2. search_knowledge_base Tool 升级

```python
@tool
def search_knowledge_base(
    query: str,
    scope: str | None = None,
    faculty: str | None = None,
    program: str | None = None,
    doc_type: str | None = None,
    top_k: int = 5,
) -> list[dict]:
    """从留学知识库中检索相关文档。
    可通过 scope/faculty/program/doc_type 过滤特定范围。
    Agent 应根据问题语义推断合适的 filter 值。"""
```

#### D3. 参数策略

| 参数 | 值 | 可配置 |
|------|---|--------|
| 初始召回 k | 30 | `RECALL_TOP_K` |
| Rerank 输出 k | 5 | `RERANK_TOP_K` |
| RRF 常数 k | 60 | `RRF_K` |
| Tag 低置信兜底 | True | `TAG_FALLBACK_ENABLED` |

#### D4. Rerank 成本优化

- 优先尝试本地 Rerank 模型（`bge-reranker-base` 或 `ms-marco-MiniLM`）
- 如果本地模型质量不够，回退到 LLM Rerank
- 可选两阶段：本地模型 30→10，LLM 10→5

#### D5. 验收标准

- [ ] 带 tag filter 的检索比全量检索准确率提升（离线评测集）
- [ ] BM25 + Vector 融合优于纯 Vector（离线评测集）
- [ ] 平均回答耗时 < 15s（P95）
- [ ] Rerank token 成本较纯 LLM Rerank 下降 50%+

---

### 阶段 E：前端升级 + 体验优化（1 周）

> 前端适配 Agent 新能力，展示 Agent 思考过程。

#### E1. Agent 思考过程可视化

- 展示 Agent 的 thought（"正在查询知识库..."）
- 展示 tool_call 和 tool_result（"检索到 5 条相关文档"）
- 展示最终 answer（流式）
- 折叠/展开推理过程

#### E2. 前端路由拆分（可选）

- `/login` — 登录注册
- `/chat` — 用户聊天主界面
- `/admin` — 管理员界面（知识库管理 + 标签审核 + 任务列表）

#### E3. Admin 标签审核台

- 查看低置信标签列表
- 逐条修正 scope/faculty/program/doc_type
- 批量通过/拒绝

#### E4. 验收标准

- [ ] 用户能看到 Agent 的思考过程和工具调用
- [ ] Admin 能审核和修正文档标签
- [ ] 非 admin 看不到管理入口

---

### 阶段 F：配置治理 + 工程完善（并行）

> 贯穿所有阶段的工程质量保障。

#### F1. 配置完善

所有核心参数外置 env：

```env
# Agent
AGENT_MAX_STEPS=10
AGENT_TIMEOUT_SECONDS=60
AGENT_MAX_TOKENS_PER_TURN=4096

# 检索
RECALL_TOP_K=30
RERANK_TOP_K=5
RRF_K=60
TAG_FALLBACK_ENABLED=True
TAG_CONFIDENCE_THRESHOLD=0.8

# 日志
LOG_LEVEL=INFO
```

启动时打印配置摘要（脱敏）。

#### F2. 错误处理标准化

```python
class AgentError(Exception): ...
class ToolTimeoutError(AgentError): ...
class ToolNotFoundError(AgentError): ...
class MaxStepsExceededError(AgentError): ...
```

所有 Tool 错误统一捕获并返回结构化错误信息给 Agent，由 Agent 决定重试或降级。

#### F3. 验收标准

- [ ] 所有核心参数可通过 env 配置
- [ ] 启动时打印配置摘要
- [ ] Tool 错误不会导致 Agent 崩溃

---

## 4. 评测与验收体系

### 4.1 离线评测集（至少 80 条）

| 类别 | 数量 | 示例 |
|------|------|------|
| 普通事实问答 | 30+ | "UM CS 硕士学费多少？" |
| 项目对比 | 10+ | "CS 和 AI 硕士有什么区别？" |
| 画像相关问答 | 15+ | "根据我的背景推荐项目" |
| 跨学院同名项目 | 10+ | "Data Science 在哪个学院？" |
| 闲聊/拒绝 | 10+ | "你好"、"帮我写代码" |
| 多步推理 | 5+ | "我 GPA 3.2，IELTS 6.5，能申什么？"（需查画像+搜知识库） |

### 4.2 指标

#### 检索质量
- 召回准确率（Recall@5）
- 首条正确率（Precision@1）
- 引用命中率

#### Agent 行为
- **Tool 选择准确率**：Agent 选对工具的比率
- **多步完成率**：需要多步推理的问题成功完成比率
- **无效调用率**：Agent 调用工具但结果未被使用的比率
- **画像补全成功率**：缺失字段被成功补全的比率

#### 性能
- 平均耗时 P50 / P95
- Rerank token 成本 / 请求
- Agent 平均步数 / 请求

### 4.3 回归规则

- 每次改动跑固定评测集
- 低于基线自动阻断合并
- Agent 行为指标纳入 CI 基线

---

## 5. 风险与规避

| 风险 | 概率 | 影响 | 规避策略 |
|------|------|------|---------|
| Agent 调用失控（死循环/幻觉 tool call） | 高 | 高 | max_steps=10 + timeout=60s + tool_whitelist |
| LLM 不调工具直接编造答案 | 中 | 高 | System Prompt 强约束 + 评测监控 |
| 标签漂移/不一致 | 中 | 中 | 固定枚举 + 归一化映射 + Admin 审核 |
| OCR/LLM 抽取误差污染画像 | 中 | 中 | 字段级置信度 + 用户确认后入库 |
| Rerank 成本过高 | 低 | 中 | 本地 rerank 优先 + 两阶段筛选 |
| Checkpointer 数据膨胀 | 低 | 低 | TTL 清理 + 定期归档 |

---

## 6. 里程碑

| 里程碑 | 周期 | 内容 | 标志性成果 |
|--------|------|------|-----------|
| **M0** | — | 已完成 | RAG Pipeline + 画像闭环 + 认证权限 |
| **M1** | 第 1~2 周 | 阶段 A | Agent ReAct Loop 上线，LLM 能自主调工具回答问题 |
| **M2** | 第 3 周 | 阶段 B | Skill 子图封装完成，简历解析和画像补全由 Agent 驱动 |
| **M3** | 第 4~5 周 | 阶段 C+D | 标签入库 + 混合检索上线，检索质量显著提升 |
| **M4** | 第 6 周 | 阶段 E+F | 前端适配 + 工程完善 + 全量评测通过 |

---

## 7. 当前立即执行清单（Next Actions）

> 按顺序执行，每完成一项打 ✅。

1. [ ] 创建 `agent/tools/` 目录，实现首批 4 个 Tool（search / get_profile / update_profile / parse_resume）
2. [ ] 创建 `agent/core.py`，用 `create_react_agent` 构建 Agent + Checkpointer
3. [ ] 编写 Agent System Prompt
4. [ ] 改造 `ChatView`：从调用 `RAGGraphRunner` 改为调用 Agent，升级 SSE 事件
5. [ ] 本地联调：验证 Agent 能自主决定搜知识库 vs 直接回答 vs 查画像
6. [ ] 编写 Agent 行为冒烟测试（5~10 条 case）
