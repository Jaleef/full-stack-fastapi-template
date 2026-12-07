# 需求 ↔ 设计一致性分析

面向“需求规格说明 ↔ 设计说明”的文档一致性分析工具：上传两份 `.docx`，完成结构切块、需求单元/原子抽取、设计要素抽取、确定性规则检查、可选语义映射，并在 Web 页面中查看结论、问题、映射与审计记录，支持 Markdown/CSV 导出。

> 当前进度 **90 / 91**，详见 [docs/implementation-order.md](docs/implementation-order.md)。
> 当前多智能体语义阶段支持**受控子集**，尚未对全部单元/要素运行；规则链路与 API/前端主链路已贯通。

## 功能

- 上传两份 docx，按页范围与来源（表格/段落/图片）切块
- 需求侧：需求表/条款抽取、单元、原子、来源关联
- 设计侧：模块、子模块、数据表、约束、页面要素抽取
- 确定性规则：编号/父级、缺字段、表题、版本、约束、术语、数据表等
- 可选语义分析：embedding + BM25F + pgvector + LLM 裁决，生成原子—要素映射
- 项目：项目管理页（新建/选择项目），点项目进入该项目的工作台（上传文档、选文档发起解析、解析历史、项目设置）
- 工作台入口记住当前项目：打开过的项目随时一键回到它的项目工作台；全局上传入口已下线，解析一律在项目内发起
- Web：项目管理、项目工作台、需求单元、设计要素、一致性页签、固定详情面板、报告页
- 导出：完整 Markdown 报告（需求/设计/问题/映射）、CSV（UTF-8 BOM）

## 技术栈

- 后端：FastAPI、SQLModel、PostgreSQL 15+ / pgvector、Alembic
- 模型：OpenAI 兼容 chat 服务；独立 OpenAI 兼容 `/embeddings` 服务
- 解析：python-docx、jieba、BM25F、pgvector、RRF
- 前端：React 19、TanStack Router/Query、Tailwind、shadcn/ui
- 测试：pytest；LLM/embedding 使用真实服务，不配置时跳过

## 目录

```text
backend/
  app/
    api/routes/          analyses / findings / mappings / utils
    core/                config / db / dependencies
    services/            docx_reader, parsing, requirements, design,
                         retrieval, mapping, checks, pipeline, exporters
    models.py            数据表
    domain.py            枚举与数据结构
  scripts/
    dev_run.py           无头规则检查（两份 docx → 问题摘要）
    run_requirement_pipeline.py
    run_design_pipeline.py
  tests/                 单元/接口/异构夹具测试
frontend/
  src/routes/            项目管理、工作台、需求、设计、一致性、报告
  src/components/Analysis/
  src/components/Requirements/
  src/components/Design/
  src/components/Projects/  项目列表、项目详情、文档库、解析弹窗
  src/hooks/useAnalysis.ts
  src/hooks/useProjects.ts
docs/
  implementation-order.md
  demo.md
```

## 快速开始

### 1. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，至少填写：

```dotenv
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/consistency_analyzer
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/consistency_analyzer_test
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=<your-key>
LLM_MODEL=deepseek-flash
EMBEDDING_BASE_URL=http://localhost:4000/v1
EMBEDDING_MODEL=Qwen3-Embedding-0.6B
EMBEDDING_DIM=1024
```

配置从项目根目录的 `.env` 读取（可由 `.env.example` 复制），且 `.env` 已被 gitignore。`EMBEDDING_BASE_URL` 可以填 base URL，代码会自动补 `/embeddings`；填完整 `/embeddings` 地址也不会重复拼接。

### 2. 准备数据库

```bash
createdb consistency_analyzer
createdb consistency_analyzer_test
psql -d consistency_analyzer -c "CREATE EXTENSION IF NOT EXISTS vector;"
psql -d consistency_analyzer_test -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

然后执行迁移：

```bash
cd backend
uv sync
uv run alembic upgrade head
```

### 3. 启动后端

```bash
cd backend
uv run uvicorn app.main:app --reload --port 8010
```

- API：`http://127.0.0.1:8010/api/v1`
- Swagger：`http://127.0.0.1:8010/docs`
- 构建后的前端：`http://127.0.0.1:8010/`

### 4. 启动前端开发服务

```bash
cd frontend
pnpm install
pnpm run dev
```

`frontend/.env` 默认：

```dotenv
VITE_API_URL=http://localhost:8010
```

如果后端端口不同，修改这里。

> 需要 Node 20+、pnpm 10+。首次安装如遇 `@swc/core` 构建脚本提示，执行 `pnpm approve-builds @swc/core`。

## 演示流程

详见 [docs/demo.md](docs/demo.md)。

最短路径：

1. 打开 `http://localhost:5173/`；
2. 点击“使用内置样例”；
3. 确认解析统计，点击“开始分析”；
4. 等待进度 100%；
5. 查看概览、问题清单、映射、审计；
6. 导出 Markdown / CSV。

也可以只用 curl：

```bash
curl -X POST http://127.0.0.1:8010/api/v1/analyses/sample
curl -X POST http://127.0.0.1:8010/api/v1/analyses/{id}/run
curl http://127.0.0.1:8010/api/v1/analyses/{id}
curl "http://127.0.0.1:8010/api/v1/analyses/{id}/export?format=csv" -o findings.csv
```

## 测试

测试使用独立数据库，首次运行会自动执行迁移；每个用例后清空业务表。

```bash
cd backend
uv run pytest -q
uv run ruff check app tests scripts
```

当前基线：

```text
179 passed
```

LLM/embedding 测试使用真实客户端：

- `real_llm`：`LLM_API_KEY` 未配置时 skip；
- `real_embedder`：`EMBEDDING_BASE_URL` 未配置时 skip；
- `tests/services/test_embeddings.py` 直接请求真实 `/embeddings`，不再使用 fake client。

## 前端构建

```bash
cd frontend
pnpm run build
```

构建产物写入 `backend/app/frontend/`，由 FastAPI 在 `/` 挂载；构建后无需单独启动 Vite。

## 常用 API

| 方法  | 路径                                           | 说明                           |
| ----- | ---------------------------------------------- | ------------------------------ |
| POST  | `/api/v1/analyses`                           | 上传两份 docx                  |
| POST  | `/api/v1/analyses/sample`                    | 使用内置样例                   |
| POST  | `/api/v1/analyses/{id}/run`                  | 后台运行                       |
| GET   | `/api/v1/analyses/{id}`                      | 进度与统计                     |
| PATCH | `/api/v1/analyses/{id}/config`               | 改来源/页范围/语义开关并重解析 |
| GET   | `/api/v1/analyses/{id}/units`                | 需求单元                       |
| GET   | `/api/v1/analyses/{id}/atoms`                | 原子需求                       |
| GET   | `/api/v1/analyses/{id}/elements`             | 设计要素                       |
| GET   | `/api/v1/analyses/{id}/mappings`             | 映射                           |
| GET   | `/api/v1/analyses/{id}/findings`             | 问题                           |
| PATCH | `/api/v1/findings/{id}`                      | 复核问题                       |
| PATCH | `/api/v1/mappings/{id}`                      | 复核映射                       |
| GET   | `/api/v1/analyses/{id}/export?format=md\|csv` | 导出                           |
| POST  | `/api/v1/projects`                         | 新建项目                       |
| GET   | `/api/v1/projects`                         | 项目列表与统计                 |
| GET   | `/api/v1/projects/{id}`                    | 项目详情                       |
| PATCH | `/api/v1/projects/{id}`                    | 改名 / 改说明                  |
| DELETE| `/api/v1/projects/{id}`                    | 删除项目（保留历史分析）       |
| POST  | `/api/v1/projects/{id}/documents`         | 上传项目文档                   |
| GET   | `/api/v1/projects/{id}/documents`         | 项目文档列表                   |
| DELETE| `/api/v1/projects/{id}/documents/{doc_id}` | 删除项目文档                   |
| GET   | `/api/v1/projects/{id}/analyses`          | 项目下的解析历史               |
| POST  | `/api/v1/projects/{id}/parse`              | 选文档发起解析                 |

### 可选语义分析

默认关闭。对样例开启受控语义阶段：

```bash
curl -X PATCH http://127.0.0.1:8010/api/v1/analyses/{id}/config \
  -H "Content-Type: application/json" \
  -d '{"semantic":true,"semantic_units":3}'
curl -X POST http://127.0.0.1:8010/api/v1/analyses/{id}/run
```

语义阶段会：

- 取前 N 个需求单元生成原子；
- 对设计要素与原子做真实 embedding；
- 用 BM25F + pgvector + RRF 召回候选；
- 调用真实 LLM 裁决；
- 保存 mapping 与语义 findings。

当前限制：只对前 20 个设计要素做向量化、前 3–20 个单元做语义分析；完整全量语义运行尚未接入。

## 无头检查

```bash
cd backend
uv run python scripts/dev_run.py
```

读取 `.env` 的页范围，解析两份样例并输出规则问题摘要到：

```text
backend/artifacts/dev_run_findings.json
```

## 已知限制

- 语义流水线是受控子集，不是全量；
- 默认不启用原子合并（`ENABLE_ATOM_MERGE=false`）；
- 没有认证/多租户；
- 没有 Docker/部署清单；
- 前端可视化走查需手工完成（H9 已做 API + 静态资源冒烟）。

## 下一步

按 [docs/implementation-order.md](docs/implementation-order.md) 继续：

- **I5**：最终演示走查
