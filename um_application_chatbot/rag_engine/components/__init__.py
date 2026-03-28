"""
rag_engine.components
~~~~~~~~~~~~~~~~~~~~~

Advanced RAG 的可组合组件层。

每个组件职责单一、可独立测试，由 graph/ 层编排调用。

组件列表:
    - query_analyzer : 查询分析 & 路由（分类 + 改写）
    - reranker       : LLM 并发重排序器（集成评分+过滤+排序）
    - generator      : 结构化生成器（CoT + Structured Output）
"""
