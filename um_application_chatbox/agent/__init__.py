"""
agent
~~~~~

Agent Core 层：基于 LangGraph ReAct 架构的留学顾问 Agent。

通过 Function Calling 让 LLM 自主决策调用工具，
替代原有的固定 DAG Pipeline。
"""

from agent.core import get_agent_runner

__all__ = ["get_agent_runner"]
