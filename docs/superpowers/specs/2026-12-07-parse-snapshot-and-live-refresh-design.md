# 重新解析：快照恢复与页面静默更新

日期：2026-12-07
状态：已确认

## 背景与问题

需求单元页与设计要素页的"重新解析"当前有两个问题：

1. **取消会丢数据**：解析一开始就清空该范围的数据并重新写入，中途取消时旧数据已被删除，只留下半成品，且 `structure_parsed` 被置为 False。
2. **页面没有反应**：解析是同步请求，点击后前端缓存里的分析状态没有变化，顶部进度条不轮询，列表也不刷新，必须手动刷新浏览器才能看到进度和新列表。

## 目标

- 点击"重新解析"后，顶部进度条立刻开始推进，两个页面的列表实时显示解析出的新数据，不需要刷新浏览器。
- 取消重新解析后，数据（结构数据与一致性结果）完整恢复到解析前的状态。

## 已确认的决策

| 决策点 | 选择 |
|---|---|
| 解析期间列表表现 | 实时显示解析出的新数据 |
| 取消后的恢复范围 | 全部恢复到解析前（结构数据 + 问题/映射/审计判定 + 解析前 stats） |
| 解析接口执行方式 | 改为后台任务，接口立即返回，页面靠轮询更新 |
| 快照存储位置 | 进程内存快照（不动数据库结构） |

## 后端设计

### 1. 解析接口改为后台任务

`POST /analyses/{id}/parse`、`/parse/requirements`、`/parse/design`：

1. 校验分析存在、当前不是 running、scope 合法；
2. 置 `status=running`、`stage=queued`、`stats.parsing=true`、`stats.parse_run_id`，提交；
3. 交给后台任务 `parse_structure_task(analysis_id, scope, bind)`，该任务使用独立会话；
4. 立即返回分析对象（状态为 running）。

`parse_structure` 保留原有的状态初始化（幂等），供后台任务与 `rerun_pipeline_task` 复用。

### 2. 清理前做快照

在 `parse_structure` 调用清理函数之前，按 scope 读取将要被删除的行并转成字典快照，同时记录解析前的 `analysis.stats`：

| scope | 快照内容 |
|---|---|
| requirements | RequirementUnit、AtomicRequirement、AtomSource、Finding、AtomMapping、ParseDecision(role=requirements) |
| design | DesignElement、Finding、AtomMapping、ParseDecision(role=design) |
| all | 以上全部 |

快照用 `model_dump()` 保存原始主键与全部字段，恢复时按原主键写回。

### 3. 取消时恢复

在 `except AnalysisCancelled` 分支：

1. 清掉该 scope 已写入的半成品（复用现有清理函数）；
2. 按外键顺序写回快照：RequirementUnit → AtomicRequirement → AtomSource → DesignElement → AtomMapping → Finding → ParseDecision；
3. 恢复解析前的 `stats`，并置 `parsing=false`、`cancelled=true`、`cancel_requested=false`；
4. 状态置 `cancelled`，`error` 写"已停止解析，已恢复上一次解析结果"。

不再把 `structure_parsed` 置为 False——数据已恢复，结构仍然有效。

### 4. 取消检查点

沿用现有 `_check_cancelled`：解析开始、需求单元批次循环、设计要素批次循环。

## 前端设计

- `useParseAnalysis` / `useParseRequirements` / `useParseDesign` 成功后把返回的分析对象写入 `["analysis", id]` 缓存。返回对象已是 running + parsing，布局的 `useAnalysisPolling` 随即开始 1.5s 轮询，顶部进度条推进。
- 两个页面在 `parsing` 期间每 1.5s 拉取列表，实时显示新数据（现有逻辑已具备，只依赖 `parsing` 标记）。
- 解析结束（完成或取消）时，`useAnalysisResultRefresh` 在 running → 非 running 的转换处统一刷新：重置结果查询、失效结构查询，列表原地替换。
- 按钮提示改为"解析已开始"；完成/停止提示由状态变化触发，不再依赖请求返回。

## 测试

- 现有解析接口测试改为轮询等待 `status` 离开 running 后再断言。
- 新增：三个解析接口立即返回 running + `stats.parsing is True`；已 running 时返回 409。
- 新增：快照恢复往返（需求 scope、设计 scope）。
- 新增端到端：解析中途请求取消后，结构数据与一致性结果的 ID 集合与解析前完全一致，`structure_parsed` 仍为 True。

## 范围

工作台的"解析文档"（scope=all）走同一套逻辑，一并覆盖。

## 已知取舍

- 快照只在进程内存中：解析中途服务重启则无法恢复（此时解析本身也已中断）。
- 快照包含向量列，内存占用随数据量线性增长；当前样例规模可接受。
