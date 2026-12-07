# 项目管理页设计

日期：2026-12-07
状态：已确认（用户批准后进入实现计划）

## 1. 背景与目标

当前应用以 `Analysis`（分析）为根记录：一次分析自带两份文档（需求、设计），
工作台 `/` 负责上传文档并创建分析，`/analysis/$analysisId` 下是需求单元、设计要素、
一致性分析、导出报告四个页签。

用户希望引入"项目"这一层：**先选择已有项目或创建新项目，再进入项目详情页选择文档来解析**。
项目是文档与多次解析的容器，文档上传一次可重复使用。

目标：

1. 新增项目管理页 `/projects`：列出项目、创建项目。
2. 新增项目详情页 `/projects/$projectId`：管理项目文档、选择文档发起解析、查看解析历史、改名/删除项目。
3. 现有分析页面（需求单元 / 设计要素 / 一致性分析 / 导出报告）保持不变，
   项目只是它们的上层容器。
4. 已有分析不丢：迁移时归入一个"默认项目"。

非目标（本次不做）：项目间文档共享、跨项目对比分析、移动分析到其他项目、项目成员与权限。

## 2. 数据模型

新增迁移 `backend/app/alembic/versions/0002_projects.py`。

### 2.1 新表 `project`

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | uuid PK | uuid4 默认值 |
| name | varchar(255) | 项目名，唯一 |
| description | text, nullable | 项目说明 |
| created_at | timestamptz | 创建时间 |
| updated_at | timestamptz | 更新时间 |

### 2.2 新表 `project_document`

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | uuid PK | |
| project_id | uuid FK → project.id, CASCADE, index | 所属项目 |
| role | varchar(16) | requirements / design，上传时的默认分类 |
| filename | varchar(512) | 原始文件名 |
| stored_path | varchar(1024) | 落盘路径 |
| sha256 | varchar(64) | 内容哈希 |
| size | integer | 字节数 |
| version_hint | varchar(64), nullable | 版本提示 |
| warnings | JSON | 解析告警 |
| created_at | timestamptz | |

### 2.3 `analysis` 新增列

`project_id`: uuid, FK → project.id, `ON DELETE SET NULL`, nullable, 建索引。

### 2.4 回填

迁移中插入一个固定 UUID 的"默认项目"（名称"默认项目"，UUID 固定为
`00000000-0000-4000-8000-000000000001`，便于测试与回滚定位），
把所有既有 `analysis` 的 `project_id` 指向它。既有 `document` 行不变。

### 2.5 为什么单独建 `project_document`

现有 `document` 表存的是"某次分析用的文档快照"，复检、导出、重解析都依赖它。
若让项目素材与它共用一张表，删除项目文档会波及历史分析。

分开后职责清晰：

- **项目文档**：素材库，上传一次、多次解析复用；
- **分析文档**：某次分析自己的快照，发起解析时把选中的两份复制一份到
  `DATA_DIR/uploads/<analysis_id>/<role>.docx`，生成 `document` 行。

代价是同一份文件在磁盘上有两份（docx 体积小，可接受）；
换来的是历史分析自包含，不受项目文档增删影响。

## 3. 后端接口

新增模块 `backend/app/api/routes/projects.py`，路由前缀 `/api/v1/projects`。
现有 `analyses.py` 的接口与行为不变，只有 `_create_analysis` 增加可选的 `project_id`。

| 方法 | 路径 | 请求体 / 参数 | 说明 |
| --- | --- | --- | --- |
| POST | `/projects` | {name, description?} | 创建项目；重名 409 |
| GET | `/projects` | - | 列表，附带 document_count / analysis_count / last_status |
| GET | `/projects/{id}` | - | 项目详情 |
| PATCH | `/projects/{id}` | {name?, description?} | 改名 / 改说明 |
| DELETE | `/projects/{id}` | - | 删项目：连带删 project_document；历史分析保留，project_id 置空 |
| GET | `/projects/{id}/documents` | - | 项目文档列表 |
| POST | `/projects/{id}/documents` | multipart: file, role | 上传文档（只接受 .docx） |
| DELETE | `/projects/{id}/documents/{doc_id}` | - | 删文档（同时删磁盘文件） |
| GET | `/projects/{id}/analyses` | - | 项目下的解析历史 |
| POST | `/projects/{id}/parse` | {requirements_document_id, design_document_id, title?} | 选文档发起解析 |

### 3.1 响应体约定

- `GET /projects` 返回 `ProjectSummary[]`：项目字段 +
  `document_count`（该项目下的项目文档数）+
  `analysis_count`（归属该项目的分析数）+
  `last_status`（该项目下最近一次分析的状态，没有分析时为 null）。
- `POST /projects/{id}/documents` 返回新建的 `ProjectDocument`。
- `POST /projects/{id}/parse` 返回 `Analysis`（与 `/analyses/{id}/parse` 一致）。
- 所有时间字段为 ISO 8601 字符串，与现有 API 保持一致。

### 3.2 发起解析的流程

`POST /projects/{id}/parse`：

1. 取项目文档，校验两个 id 都属于本项目（否则 404），角色分别为 requirements / design（否则 400）。
2. 复制两份文件到新的分析目录，调用现有的 `_create_analysis` 建 analysis 与两条 `document` 行，
   并写入 `project_id`。
3. 置 `status=running`、`stats.parsing=true`、`progress=0`、`stage=queued`，
   交给后台任务 `parse_structure_task` 执行（与 `/analyses/{id}/parse` 一致）。
4. 返回 analysis，前端立即显示进度条从 0 开始。

`title` 缺省时取需求文档的文件名主干（与现有 `create_analysis` 的默认值一致）。
`project_id` 在建分析时写入；`updated_at` 在改名、改说明时刷新。

解析本身复用现有流水线、快照/取消恢复逻辑，不做改动。

### 3.3 错误处理

| 情况 | 状态码 | 提示 |
| --- | --- | --- |
| 项目名重复 | 409 | 项目名已存在 |
| 文档不属于该项目 / 不存在 | 404 | 文档不存在 |
| 角色不匹配 | 400 | 请选择需求文档 / 请选择设计文档 |
| 上传非 .docx | 400 | 只接受 .docx 文件 |
| 文档解析失败 | 400 | 文档解析失败：<原因> |

## 4. 前端

### 4.1 路由

TanStack Router 文件路由（目录 `frontend/src/routes`）：

- `/projects` → 项目管理页
- `/projects/$projectId` → 项目详情页

### 4.2 页面结构

**项目管理页 `/projects`**

- 项目卡片列表：名称、说明、文档数、分析数、更新时间；
- "新建项目"：名称 + 说明，提交后进入详情页。

**项目详情页 `/projects/$projectId`**

- 顶部：项目名、说明、"开始解析"、"改名"、"删除项目"；
- 文档库：复用现有 `DropZone` 组件上传（上传时选角色 requirements/design），
  列表显示文件名 / 角色 / 大小 / 时间，可删除；
- 解析历史：该项目的分析列表（名称、状态、创建时间、"进入"按钮）；
- "开始解析"弹窗：各选一份需求文档与设计文档 → 确认 → 调 `POST /parse` →
  跳转 `/analysis/$analysisId/requirements`；
  项目里没有可用文档时按钮禁用并提示"请先上传文档"。

### 4.3 侧边栏

第一项改为"项目管理"（`/projects`），"工作台"（`/`）保留为次级入口。

### 4.4 代码组织

- `frontend/src/hooks/useProjects.ts`：useProjects、useProject、useCreateProject、
  useUpdateProject、useDeleteProject、useProjectDocuments、useUploadProjectDocument、
  useDeleteProjectDocument、useParseProject；
- `frontend/src/components/Projects/`：ProjectCard、ProjectDocumentPanel、
  ProjectParseDialog、ProjectSettingsDialog 等；
- 复用 `frontend/src/components/Analysis/UploadPanel.tsx` 里的 `DropZone`（需要导出它）。

### 4.5 客户端类型

后端接口就绪后重新导出 `frontend/openapi.json`，在 `frontend/` 下执行
`pnpm generate-client`（@hey-api/openapi-ts），生成 `ProjectsService` 与
`Project` / `ProjectDocument` 类型。

## 5. 数据流

上传文档 → 落 `DATA_DIR/uploads/projects/<project_id>/` →
点"开始解析"选两份 → 后端复制进 `uploads/<analysis_id>/` → 建 analysis + 两条 document 行 →
后台解析 → 前端跳到该分析的需求单元页，顶部进度条从 0 走到 100 →
完成后回到项目详情页，解析历史里出现这一条。

## 6. 测试

后端新增 `backend/tests/api/test_projects.py`：

- 创建 / 列表 / 详情 / 改名 / 删除项目；
- 上传文档、列表、删除文档；
- 用项目文档发起解析：断言返回 `running`、`stats.parsing=true`、`project_id` 正确，
  等解析完成后项目分析列表含它，文件已复制到分析目录；
- 失败用例：项目重名 409、角色不匹配 400、跨项目文档 404。

前端无自动化测试框架，只做 `tsc -p tsconfig.build.json --noEmit` 与 biome 检查。

## 7. 风险与取舍

- 文档复制一份到分析目录：磁盘双份，换历史分析自包含。
- 迁移只加表加列并回填，不改写既有分析数据。
- 项目删除后历史分析 `project_id` 置空，出现在"未归类"分组，不丢结果。
- 迁移需要人工执行 `alembic upgrade head`。
