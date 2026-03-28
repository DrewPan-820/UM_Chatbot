# ml-serve 接口文档

**Base URL**：`http://<host>:<port>`（默认 `http://127.0.0.1:18080`）  
**Content-Type**：`application/json`（除 GET 外）

---

## 交互式文档（自动生成）

服务启动后，浏览器打开：

| 地址 | 说明 |
|------|------|
| `/docs` | [Swagger UI](https://swagger.io/tools/swagger-ui/)，可在线试请求 |
| `/redoc` | [ReDoc](https://github.com/Redocly/redoc) 排版文档 |
| `/openapi.json` | OpenAPI 3.0 原始 JSON，可导入 Postman / 代码生成 |

---

## 1. 健康检查

**`GET /health`**

无请求体。

**响应 `200`**

```json
{ "status": "ok" }
```

---

## 2. 模型列表

**`GET /v1/models`**

无请求体。

**响应 `200`**

```json
{
  "object": "list",
  "data": [
    { "id": "BAAI/bge-m3", "object": "model", "owned_by": "local" },
    { "id": "BAAI/bge-reranker-v2-m3", "object": "model", "owned_by": "local" }
  ]
}
```

`id` 随环境变量 `EMBEDDING_MODEL` / `RERANKER_MODEL` 变化。

---

## 3. 向量（本服务原生）

**`POST /v1/embed`**

将多条文本编码为向量；默认 **L2 归一化**（与常见 BGE 用法一致）。

### 请求体

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `inputs` | `string[]` | 是 | 待编码文本列表，至少 1 条 |
| `normalize` | `boolean` | 否，默认 `true` | 是否对向量做 L2 归一化 |

### 响应 `200`

| 字段 | 类型 | 说明 |
|------|------|------|
| `model` | `string` | 实际使用的 embedding 模型 id |
| `embeddings` | `number[][]` | 与 `inputs` 顺序一致；默认 BGE-M3 为 **1024 维** |
| `dim` | `integer` | 单条向量维度 |

### 错误

| HTTP | 说明 |
|------|------|
| `400` | `inputs` 为空 |

### 示例

```bash
curl -s http://127.0.0.1:18080/v1/embed \
  -H 'Content-Type: application/json' \
  -d '{"inputs":["hello","world"],"normalize":true}'
```

---

## 4. 向量（OpenAI 兼容子集）

**`POST /v1/embeddings`**

字段风格接近 OpenAI Embeddings API，便于部分客户端直接改 base URL 试用。**内部与 `/v1/embed` 相同逻辑**，且 **固定 `normalize=true`**。

### 请求体

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `input` | `string` 或 `string[]` | 是 | 单条或多条文本 |
| `model` | `string` | 否 | 当前 **忽略**，实际模型由服务端 `EMBEDDING_MODEL` 决定 |

### 响应 `200`

| 字段 | 类型 | 说明 |
|------|------|------|
| `object` | `string` | 固定 `"list"` |
| `model` | `string` | 实际 embedding 模型 id |
| `data` | `array` | 每项含 `object: "embedding"`、`embedding: number[]`、`index: number` |

### 错误

| HTTP | 说明 |
|------|------|
| `400` | `input` 为空或缺省 |

### 示例

```bash
curl -s http://127.0.0.1:18080/v1/embeddings \
  -H 'Content-Type: application/json' \
  -d '{"input":["a","b"]}'
```

---

## 5. 重排序（Rerank）

**`POST /v1/rerank`**

给定 **查询** 与 **候选文档列表**，用交叉编码器打分，按分数 **从高到低** 返回排序结果。

### 请求体

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `query` | `string` | 是 | 查询文本 |
| `documents` | `string[]` | 是 | 候选文档，至少 1 条 |
| `top_n` | `integer \| null` | 否 | 只返回前 `top_n` 条；不传则返回 **全部**（仍按分数排序） |

### 响应 `200`

| 字段 | 类型 | 说明 |
|------|------|------|
| `model` | `string` | 实际使用的 reranker 模型 id |
| `results` | `array` | 排序后的列表 |
| `results[].index` | `integer` | 该文档在请求 `documents` 中的 **原始下标** |
| `results[].score` | `number` | 相关性分数（越大越相关，具体范围依模型而定） |
| `results[].document` | `string` | 文档原文 |

### 错误

| HTTP | 说明 |
|------|------|
| `400` | `documents` 为空 |

### 示例

```bash
curl -s http://127.0.0.1:18080/v1/rerank \
  -H 'Content-Type: application/json' \
  -d '{"query":"什么是 RAG","documents":["RAG 是检索增强生成","今天天气不错"],"top_n":2}'
```

---

## 通用说明

- **首次调用** embedding 或 rerank 会各自 **懒加载模型**，延迟可能较长；同一进程内后续请求会快很多。
- **CORS**：当前未默认开启跨域；若浏览器直连需自行在中间层代理或给 FastAPI 加 CORS 中间件。
- 环境变量（模型路径、离线模式、端口等）见仓库根目录 `README.md`。
