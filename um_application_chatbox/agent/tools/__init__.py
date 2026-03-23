"""
agent.tools
~~~~~~~~~~~~

Agent 可调用的标准化 Tool 集合。

每个 Tool 满足：
- @tool 装饰器 + 明确 docstring（供 LLM 理解何时使用）
- Pydantic schema 自动生成
- 通过 RunnableConfig 注入运行时上下文（user_id 等）
"""

from agent.tools.search import search_knowledge_base
from agent.tools.profile import get_user_profile, update_user_profile
from agent.tools.resume import parse_resume
from agent.tools.memory import manage_memory, search_memory

ALL_TOOLS = [
    search_knowledge_base,
    get_user_profile,
    update_user_profile,
    parse_resume,
    manage_memory,
    search_memory,
]

__all__ = [
    "search_knowledge_base",
    "get_user_profile",
    "update_user_profile",
    "parse_resume",
    "manage_memory",
    "search_memory",
    "ALL_TOOLS",
]
