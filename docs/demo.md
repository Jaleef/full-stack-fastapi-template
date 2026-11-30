# 演示脚本

目标：在 10 分钟内从零跑通“上传 → 解析 → 运行 → 查看问题/映射/审计 → 导出”。

## 0. 前置

- 已按 README 创建 `.env` 与两个数据库；
- 已执行 `uv run alembic upgrade head`；
- 后端运行在 `http://127.0.0.1:8010`；
- 前端开发服务运行在 `http://localhost:5173`（或直接访问后端 `/`）。

```bash
cd backend
uv run uvicorn app.main:app --reload --port 8010
```

```bash
cd frontend
pnpm dev
```

## 1. 创建样例分析

打开 `http://localhost:5173/`。

点击：

```text
使用内置样例
```

预期：

- 自动创建分析；
- 显示两份文档统计；
- 需求文档约 244 块（按 `.env` 页范围 30–40）；
- 设计文档约 1405 块。

如果页范围是 1–0（全量），块数会更多。

## 2. 解析确认

检查：

```text
需求单元 / 设计要素 / 表 / 页
```

可切换来源：

```text
全部结构块 / 仅表格 / 仅段落 / 仅图片
```

点击“应用来源并重解析”，块数应变化。

## 3. 开始分析

点击“开始分析”。

预期进度阶段：

```text
queued → parse → units → design → audit → rules → aggregate → done
```

规则流水线通常数秒完成。

## 4. 查看概览

完成后详情页显示：

- 结论；
- 需求单元约 86；
- 设计要素约 124；
- 问题约 144；
- 维度状态；
- Top 10 问题。

当前样例的典型问题：

```text
RQ-PARENT-MISSING    68
DS-FIELD-MISSING     57
DS-CAPTION-MISMATCH  17
DS-CODE-DUPLICATE     1
DS-TERM-DRIFT         1
```

> 68 条父需求缺失主要是需求只解析 30–40 页导致，父需求可能在前文；演示时需说明。

## 5. 问题清单与复核

进入“问题清单”：

1. 按 severity=minor、dimension=completeness 过滤；
2. 打开一条问题；
3. 查看关联对象、证据、建议；
4. 填备注“演示复核”；
5. 点击“已确认”；
6. 关闭 Sheet，列表状态应变为“已确认”。

## 6. 映射与审计

默认规则流水线没有原子/映射：

- 映射三视图显示“暂无原子—要素映射”；
- 审计页可查看块判定与原因。

如需演示语义映射，先通过 API 开启受控语义：

```bash
curl -X PATCH http://127.0.0.1:8010/api/v1/analyses/{id}/config \
  -H "Content-Type: application/json" \
  -d '{"semantic":true,"semantic_units":3}'
curl -X POST http://127.0.0.1:8010/api/v1/analyses/{id}/run
```

预期：

```text
semantic.units = 3
semantic.atoms = 3
semantic.mappings ≈ 6
```

完成后：

- 映射页可按需求、按设计、矩阵查看；
- 审计页“合并组/边来源”有数据；
- 总 findings = 规则最近一次 + 语义。

## 7. 导出

详情页右上角：

```text
Markdown / CSV
```

预期下载成功。CSV 用 Excel 打开中文不乱码（UTF-8 BOM）。

## 8. 复检（可选）

调用：

```bash
curl -X POST http://127.0.0.1:8010/api/v1/analyses/{id}/rerun
```

新分析 `previous_id` 指向旧分析；完成后 `diff` 显示：

```text
new / closed / persisting
```

## 常见问题

### embedding 404

检查 `.env.local`：

```dotenv
EMBEDDING_BASE_URL=http://host:4000/v1
```

代码会请求 `.../v1/embeddings`。若服务要求完整地址，也可直接填 `.../v1/embeddings`。

### 页面显示 0 个需求单元

检查需求页范围：

```dotenv
REQUIREMENT_PAGE_START=30
REQUIREMENT_PAGE_END=40
```

合成的小文档需要改成 `1` / `0`，或在分析配置里覆盖。

### `pnpm run build` 报 `@swc/core` 构建脚本

```bash
cd frontend
pnpm approve-builds @swc/core
pnpm install
```

### 运行一直停在 semantic

语义阶段需要真实 LLM 与 embedding；检查：

```bash
curl http://127.0.0.1:8010/api/v1/utils/dependencies/
```

失败时 `analysis.error` 会给出具体原因。
