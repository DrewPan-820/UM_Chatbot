"""
agent.core
~~~~~~~~~~~

Agent Core：基于 LangGraph ReAct 架构构建留学顾问 Agent。

核心组件：
- create_react_agent：LLM + Tools 的 ReAct 循环
- PyMySQLSaver：多轮对话状态持久化（MySQL）
- WeaviateMemoryStore：跨会话长期记忆（Weaviate 持久化 + 语义检索）
- trim_messages：上下文窗口管理，防止 token 溢出
- interrupt / Command：标准 Human-in-the-Loop（图暂停→前端确认→图恢复）
- SSE 流式输出：将 Agent 事件映射为 SSE 格式
- 心跳机制：工具执行期间定期发送 heartbeat，防止代理层断连
"""

from __future__ import annotations

import json
import logging
import os
import queue
import threading
from typing import Any, Generator

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.messages.utils import trim_messages
from langchain_openai import ChatOpenAI
from langgraph.types import Command

from langgraph.checkpoint.mysql.pymysql import PyMySQLSaver
from langgraph.prebuilt import create_react_agent

from agent.prompt import SYSTEM_PROMPT
from agent.tools import ALL_TOOLS
from rag_engine.config import get_config

logger = logging.getLogger(__name__)

AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "10"))
AGENT_TIMEOUT_SECONDS = int(os.getenv("AGENT_TIMEOUT_SECONDS", "120"))
HEARTBEAT_INTERVAL_SECONDS = 5


def _build_prompt(state: dict) -> list:
    """构建带有长期记忆注入的 prompt。

    在每次 LLM 调用前，自动从 Weaviate 中语义检索相关记忆，
    注入到 system prompt 中，让 LLM 无需主动搜索即可利用历史上下文。
    """
    from django.conf import settings as django_settings

    user_memories = ""
    config = state.get("configurable") or {}
    user_id = config.get("user_id")
    inject_limit = getattr(django_settings, "MEMORY_AUTO_INJECT_LIMIT", 5)
    trim_max_tokens = getattr(django_settings, "CHAT_TRIM_MAX_TOKENS", 8000)

    if user_id:
        last_msg = state["messages"][-1] if state["messages"] else None
        query_text = last_msg.content if last_msg and hasattr(last_msg, "content") else ""
        if query_text:
            try:
                from agent.memory_store import get_memory_store
                store = get_memory_store()
                items = store.search(user_id, query_text, inject_limit)
                if items:
                    memories_text = "\n".join(f"- {m['content']}" for m in items)
                    user_memories = f"""

## 用户历史记忆（系统自动检索，仅供参考）
<memories>
{memories_text}
</memories>
"""
            except Exception:
                logger.debug("Weaviate 检索记忆失败，跳过", exc_info=True)

    system_content = SYSTEM_PROMPT + user_memories

    trimmed = trim_messages(
        state["messages"],
        max_tokens=trim_max_tokens,
        token_counter=len,
        strategy="last",
        start_on="human",
        include_system=True,
    )
    return [{"role": "system", "content": system_content}, *trimmed]


class AgentRunner:
    """留学顾问 Agent 执行器。

    封装 LangGraph ReAct Agent，提供流式 SSE 输出。
    集成三层记忆：
    - Checkpointer (PyMySQLSaver)：短期对话状态持久化（MySQL）
    - trim_messages：上下文窗口管理
    - WeaviateMemoryStore：跨会话长期记忆

    Human-in-the-Loop：
    - 工具内 interrupt() 暂停图执行 → 前端确认 → Command(resume=) 恢复
    """

    def __init__(self) -> None:
        config = get_config()

        self._llm = ChatOpenAI(
            model=config.llm_model_name,
            openai_api_key=config.openai_api_key,
            openai_api_base=config.openai_base_url,
            temperature=0,
        )

        import pymysql

        self._mysql_conn = pymysql.connect(
            host=os.getenv("MYSQL_HOST", "127.0.0.1"),
            port=int(os.getenv("MYSQL_PORT", "3307")),
            user=os.getenv("MYSQL_USER", "root"),
            password=os.getenv("MYSQL_PASSWORD", ""),
            database=os.getenv("MYSQL_DATABASE", "um_chatbot"),
            autocommit=True,
        )
        self._checkpointer = PyMySQLSaver(self._mysql_conn)
        self._checkpointer.setup()

        self._agent = create_react_agent(
            model=self._llm,
            tools=ALL_TOOLS,
            prompt=_build_prompt,
            checkpointer=self._checkpointer,
        )

        logger.info(
            "AgentRunner 初始化完成 (model=%s, tools=%d, checkpointer=PyMySQLSaver, memory=Weaviate)",
            config.llm_model_name,
            len(ALL_TOOLS),
        )

    def _make_config(self, session_id: str, user_id: int) -> dict:
        return {
            "configurable": {
                "thread_id": session_id,
                "user_id": user_id,
            },
        }

    def _process_stream(
        self,
        stream_input: Any,
        run_config: dict,
        session_id: str,
    ) -> Generator[tuple[str, dict[str, Any]], None, None]:
        """通用的流式处理逻辑，用于 stream() 和 resume() 共享。

        采用 线程 + 队列 架构：Agent 在后台线程运行，主线程从队列消费事件。
        当工具执行导致队列长时间无事件时，主线程自动 yield 心跳保持连接。

        流结束后自动检测 interrupt，如有则 yield profile_conflict 事件。
        """
        _SENTINEL = "_sentinel"
        eq: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()

        def _worker() -> None:
            step_count = 0
            all_sources: list[dict] = []
            tools_used: list[str] = []

            try:
                for event in self._agent.stream(
                    stream_input,
                    config=run_config,
                    stream_mode="updates",
                ):
                    for _node_name, state_update in event.items():
                        if not isinstance(state_update, dict):
                            continue
                        messages = state_update.get("messages", [])

                        for msg in messages:
                            if isinstance(msg, AIMessage):
                                step_count += 1

                                if msg.tool_calls:
                                    for tc in msg.tool_calls:
                                        tool_name = tc.get("name", "unknown")
                                        tool_args = tc.get("args", {})
                                        tools_used.append(tool_name)
                                        eq.put((
                                            "tool_call",
                                            {"tool": tool_name, "args": tool_args},
                                        ))
                                        logger.info(
                                            "Agent tool_call: %s(%s)",
                                            tool_name,
                                            json.dumps(tool_args, ensure_ascii=False)[:100],
                                        )

                                    if msg.content:
                                        eq.put(("thought", {"content": msg.content}))

                                elif msg.content:
                                    eq.put(("answer", {"content": msg.content}))

                            elif isinstance(msg, ToolMessage):
                                tool_name = getattr(msg, "name", "") or "unknown"
                                content_str = msg.content or ""

                                if tool_name == "search_knowledge_base":
                                    try:
                                        parsed = json.loads(content_str)
                                        if isinstance(parsed, list):
                                            all_sources.extend(parsed)
                                        preview = f"找到 {len(parsed) if isinstance(parsed, list) else 0} 条相关文档"
                                    except (json.JSONDecodeError, TypeError):
                                        preview = content_str[:100]
                                else:
                                    try:
                                        parsed = json.loads(content_str)
                                        if isinstance(parsed, dict):
                                            preview = parsed.get("message", content_str[:100])
                                        else:
                                            preview = content_str[:100]
                                    except (json.JSONDecodeError, TypeError):
                                        preview = content_str[:100]

                                eq.put((
                                    "tool_result",
                                    {"tool": tool_name, "result_preview": preview},
                                ))

                    if step_count > AGENT_MAX_STEPS:
                        logger.warning("Agent 达到最大步数 (%d)，强制结束", AGENT_MAX_STEPS)
                        eq.put(("answer", {
                            "content": "抱歉，我在处理这个问题时步骤过多，已给出目前的最佳回答。",
                        }))
                        break

                # --- 流结束后检测 interrupt ---
                state = self._agent.get_state(run_config)
                interrupt_data = None
                if state.tasks:
                    for task in state.tasks:
                        interrupts = getattr(task, "interrupts", None)
                        if interrupts:
                            for intr in interrupts:
                                if isinstance(intr.value, dict) and intr.value.get("type") == "profile_conflict":
                                    interrupt_data = intr.value
                                    break
                        if interrupt_data:
                            break

                eq.put(("meta", {
                    "sources": all_sources,
                    "tools_used": tools_used,
                    "steps": step_count,
                    "session_id": session_id,
                }))

                if interrupt_data:
                    eq.put(("profile_conflict", {
                        "conflicts": interrupt_data.get("conflicts", {}),
                        "auto_applied": interrupt_data.get("auto_applied", {}),
                    }))
                    logger.info("Agent interrupted: profile_conflict with %d conflicts",
                                len(interrupt_data.get("conflicts", {})))
                else:
                    eq.put(("done", {}))

            except Exception:
                logger.exception("Agent 执行异常")
                eq.put(("error", {"message": "服务器内部错误，请稍后重试。"}))
            finally:
                eq.put((_SENTINEL, {}))

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()

        idle_seconds = 0.0
        while True:
            try:
                event_type, data = eq.get(timeout=HEARTBEAT_INTERVAL_SECONDS)
                idle_seconds = 0.0
                if event_type == _SENTINEL:
                    break
                yield (event_type, data)
            except queue.Empty:
                idle_seconds += HEARTBEAT_INTERVAL_SECONDS
                if idle_seconds >= AGENT_TIMEOUT_SECONDS:
                    logger.warning("Agent 超时 (%ds)，强制结束", AGENT_TIMEOUT_SECONDS)
                    yield ("error", {
                        "message": f"处理超时（{AGENT_TIMEOUT_SECONDS}s），请简化问题后重试。",
                    })
                    break
                yield ("heartbeat", {})

        thread.join(timeout=5)

    def _cancel_pending_interrupt(self, config: dict) -> None:
        """如果 session 有未处理的 interrupt，自动取消（保留画像原值）。

        场景：用户触发了冲突确认卡片但没有点击确认，直接继续聊天。
        需要先让被中断的工具以"跳过冲突字段"的方式完成，
        否则 checkpoint 里的 AIMessage.tool_calls 没有对应的 ToolMessage，
        会导致 LLM 校验失败。
        """
        try:
            state = self._agent.get_state(config)
            if not state or not state.tasks:
                return
            has_interrupt = any(getattr(t, "interrupts", None) for t in state.tasks)
            if not has_interrupt:
                return
            logger.info(
                "Auto-cancelling pending interrupt for thread %s",
                config["configurable"]["thread_id"],
            )
            for event in self._agent.stream(
                Command(resume={}),
                config=config,
                stream_mode="updates",
            ):
                pass
        except Exception:
            logger.debug("Failed to cancel pending interrupt", exc_info=True)

    def stream(
        self,
        question: str,
        user_id: int,
        session_id: str,
    ) -> Generator[tuple[str, dict[str, Any]], None, None]:
        """流式执行 Agent，逐步 yield SSE 事件。

        Args:
            question:   用户问题
            user_id:    当前用户 ID（注入到 Tool 的 RunnableConfig）
            session_id: 会话 ID（用于多轮状态持久化的 thread_id）

        Yields:
            (event_type, data) 元组，event_type 为 SSE 事件名。
        """
        run_config = self._make_config(session_id, user_id)
        self._cancel_pending_interrupt(run_config)
        input_msg = {"messages": [HumanMessage(content=question)]}
        yield from self._process_stream(input_msg, run_config, session_id)

    def resume(
        self,
        user_choice: dict[str, Any],
        user_id: int,
        session_id: str,
    ) -> Generator[tuple[str, dict[str, Any]], None, None]:
        """恢复被 interrupt 暂停的图执行。

        用户在前端确认冲突解决后调用此方法，
        通过 Command(resume=user_choice) 恢复图执行。

        Args:
            user_choice:  用户选择的字段值，如 {"ielts": 6.5}
            user_id:      当前用户 ID
            session_id:   会话 ID

        Yields:
            (event_type, data) 元组，event_type 为 SSE 事件名。
        """
        resume_cmd = Command(resume=user_choice)
        run_config = self._make_config(session_id, user_id)
        logger.info("Agent resume: session=%s user_choice=%s", session_id, user_choice)
        yield from self._process_stream(resume_cmd, run_config, session_id)


_instance: AgentRunner | None = None
_lock = threading.Lock()


def get_agent_runner() -> AgentRunner:
    """获取 AgentRunner 单例（线程安全）。"""
    global _instance
    if _instance is None:
        with _lock:
            if _instance is None:
                _instance = AgentRunner()
    return _instance
