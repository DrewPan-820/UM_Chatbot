# 本地 Embedding / Reranker 模型存放说明

## 为什么不放在 `um_application_chatbot/` 里？

- 模型体积大，且通常**多个项目共用**同一套权重（本聊天机器人、其它 RAG、实验脚本等）。
- 业务仓库只负责 **HTTP 地址配置**（`EMBEDDING_API_BASE`、`RERANKER_API_BASE`），**不负责**托管 `.safetensors` 文件。

## 推荐目录（任选其一）

将权重放在**任意固定路径**，与当前仓库平级或放在用户目录下即可，例如：

| 示例路径 | 说明 |
|----------|------|
| `~/Models/embeddings/` | 用户主目录下统一管理 |
| `~/ml-models/bge-m3/` | 按模型分子目录 |
| `/opt/ml-models/` | 单机多用户或服务器 |

HuggingFace 默认缓存一般为 `~/.cache/huggingface/hub`，也可把服务里的 `HF_HOME` 指到上述目录之一，实现「下载一次、多项目复用」。

## 与本项目如何对接？

1. 在本地启动 **独立的 Embedding/Reranker HTTP 服务**（FastAPI、TEI 等），在代码里 `model_name_or_path` 指向你上面的磁盘路径。
2. 在 `um_application_chatbot/env` 中只配置服务地址，例如：
   - `EMBEDDING_API_BASE=http://127.0.0.1:8001`
   - `RERANKER_API_BASE=http://127.0.0.1:8002`（可选）

无需把模型复制进 `um-chatbot` 仓库。

## 与 `um_application_chatbot/data/` 的关系

`data/` 仅用于本项目的**运行时数据**（若使用），**不用于**存放供多项目共享的基座模型。共享模型请始终使用本页所述的仓库外路径。
