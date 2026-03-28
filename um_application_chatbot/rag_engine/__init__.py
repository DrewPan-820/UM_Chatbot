"""
rag_engine
~~~~~~~~~~

留学申请答疑 Agentic RAG 引擎。

基于 LangGraph 的有向图工作流：
    analyze_query → retrieve → rerank → generate
支持查询路由、文档评分、LLM 重排序、CoT 推理、失败重试。

此模块完全独立于 Django，包含：
- ``config``         : 全局配置管理
- ``data_pipeline``  : 文档加载与分块
- ``vector_store``   : Weaviate 向量检索
- ``components``     : 可组合组件（query_analyzer, reranker, generator）
- ``graph``          : LangGraph 状态机（节点 / 边 / 编排）
- ``chain``          : 统一入口（invoke + stream）
"""
