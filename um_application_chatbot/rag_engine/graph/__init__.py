"""
rag_engine.graph
~~~~~~~~~~~~~~~~

V2 Advanced RAG 的 LangGraph 工作流层。

使用有向图（StateGraph）编排各 component，支持：
- 条件路由（按查询类型分流）
- 相关性检查（文档质量不够时重试）
- 循环控制（防止无限重试）

模块结构：
    - state.py   : 图的全局状态定义
    - nodes.py   : 图节点（每个节点调用一个 component）
    - edges.py   : 条件边逻辑
    - builder.py : 图构建 & 编译入口
"""
