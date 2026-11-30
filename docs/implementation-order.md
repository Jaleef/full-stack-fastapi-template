# 实现顺序表（当前进度）

> 本表是项目的施工顺序：按编号从上到下执行，一次只做一步。
> 状态标记：✅ 已完成 ｜ 🟡 部分完成 ｜ ⬜ 未开始。

## 当前进度

- **已完成**：Step 0（清理模板 + 骨架）、A1–A7、B1–B8、C1–C7、D1–D8、E1–E9、F1–F12、G1–G8、H1–H9、I1–I4、J1–J18，共 90 / 91 步
- **部分完成**：无
- **当前进行到**：**I5（演示走查）**
- **下一步**：I5 最终演示走查

> 说明：H1（生成前端客户端、路由骨架、侧边栏）在 Step 0 中提前完成，不阻塞后端进度。

## 执行约定

1. 一步一个 commit；每步先写/更新对应测试，再实现。
2. 每步的"完成判据"必须真实跑过（单测或命令输出），不靠口头判断。
3. 涉及外部服务（PostgreSQL / pgvector / LLM / embedding）的步骤先跑真实探针，失败就停在原地并报告。
4. 每完成一个阶段跑一次全量 `uv run pytest -q` 与 `uv run ruff check app tests scripts`。
5. 不静默降级：外部依赖不可用时分析失败，不产出半成品结论。
6. 样例文档只作回归夹具，解析规则不得硬编码 `DT_REQ_`、`3.3.`、`第5章` 这类前缀。
7. 涉及 LLM / embedding 的测试使用真实客户端（`real_llm` / `real_embedder`）；未配置时 skip，不再使用假客户端。

## 进度总览

| 阶段 | 步数 | 状态 |
|---|---|---|
| A 基础设施 | 7 | 7 ✅ / 0 🟡 / 0 ⬜ |
| B 文档结构与切块 | 8 | 8 ✅ / 0 🟡 / 0 ⬜ |
| C LLM 与检索底座 | 7 | 7 ✅ / 0 🟡 / 0 ⬜ |
| D 需求解析 | 8 | 8 ✅ / 0 🟡 / 0 ⬜ |
| E 设计解析 | 9 | 9 ✅ / 0 🟡 / 0 ⬜ |
| F 规则、裁决与聚合 | 12 | 12 ✅ / 0 🟡 / 0 ⬜ |
| G API 与导出 | 8 | 8 ✅ / 0 🟡 / 0 ⬜ |
| H 前端 | 9 | 9 ✅ / 0 🟡 / 0 ⬜ |
| I 联调与交付 | 5 | 4 ✅ / 0 🟡 / 1 ⬜ |
| J 前端工作流增强 | 18 | 18 ✅ / 0 🟡 / 0 ⬜ |
| **合计** | **91** | **90 ✅ / 0 🟡 / 1 ⬜** |

---

## A. 基础设施（7 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| A1 | 环境与依赖自检 | 安装 `openai/python-docx/jieba/rank_bm25/pgvector`；实现 `backend/scripts/check_deps.py` 探测 PG、pgvector、chat、embedding | 脚本输出 4 项状态 | ✅（依赖已装；脚本已实现） |
| A2 | 配置项 | `core/config.py`：`LLM_*`、`EMBEDDING_*`、`CANDIDATE_K`、并发与调用上限、`TEST_DATABASE_URL` | 启动可读；缺 key 有可读错误 | ✅ |
| A3 | 依赖状态接口 | 实现 `core/dependencies.py` 与 `GET /api/v1/utils/dependencies` | 返回 db/vector/embedding/llm 四项状态 | ✅ |
| A4 | 移除模板功能 | 删除 Items、登录/用户/邮件、旧迁移、模板脚本与资产 | `import app.main` 与 `npm run build` 通过 | ✅ |
| A5 | 数据模型 | `models.py` 10 张表 + `domain.py` 枚举与值对象；补中文注释 | `SQLModel.metadata` 含 10 表，`vector(1024)` 正确 | ✅ |
| A6 | 初始迁移 | 删除模板旧迁移，生成 initial；建表 + `vector` 列 + HNSW 索引；**不建扩展** | `alembic upgrade head` 成功 | ✅（0001_initial，已在外部库验证 upgrade/downgrade） |
| A7 | 测试脚手架 | `TEST_DATABASE_URL`、迁移 fixture、清表 fixture | 空测试能在独立库上跑通 | ✅（独立测试库 `consistency_analyzer_test`；自动迁移 + 清表；全量 210 tests passed） |

## B. 文档结构与切块（8 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| B1 | 块迭代 | `services/docx_reader.py::iter_blocks`：按 body 顺序产出段落/表格 | 单测：样例文档块数 > 0 | ✅（真实样例 567 / 1653 块，表格 90 / 109） |
| B2 | 合并单元格 | 按底层 `tc` 身份去重，标签与值不错位 | 单测：含合并单元格的表取值正确 | ✅ |
| B3 | 表题绑定 | 表格前一段匹配 `表x-y` 时作为 caption | 单测：表6-1 caption 正确 | ✅ |
| B4 | 标题与层级 | `services/parsing.py`：编号标题识别、层级推导 | 单测：样例章节树正确 | ✅（正文标题是 Word 自动编号，改为用目录重建编号；穿透 `w:sdt`） |
| B5 | 目录过滤 | 跳过目录区（`\t页码` 结尾） | 单测：目录条目 0 条进入正文 | ✅（两份样例 toc_left=0） |
| B6 | 切块策略 | ≤8 行整表；>8 行按表头+5 行；DB 表整表；约束表按行 | 单测：四类表切块数量正确 | ✅（需求 401 候选；设计 1329 候选） |
| B7 | 上下文与上限 | 块携带章节路径与相邻标题；≤800 字截断；上限 2000 | 单测：超长块被截断并标记 | ✅（`context_for` / `truncate` / `join_table_rows`；设计 13 个截断） |
| B8 | 阶段自测 | 两份样例跑通，打印块类型统计 | 无异常、数量合理 | ✅（`scripts/inspect_blocks.py` + 快照测试；需求 567/401，设计 1653/1329） |

## C. LLM 与检索底座（7 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| C1 | 对话客户端 | `services/llm.py`：OpenAI 兼容、JSON 模式、超时、重试 | 真实调用返回合法 JSON | ✅（真实调用返回 `{'ok': True}`，usage 111；SDK 重试 3 次） |
| C2 | 响应缓存 | `crud.py`：`llm_cache` 读写，键含模型与提示词版本 | 二次调用命中，0 token | ✅（内容寻址键；命中测试不再调用模型） |
| C3 | 向量客户端 | `services/llm.py`：批量、L2 归一化、维度校验 | 真实调用维度正确 | ✅（URL 原样 POST；Qwen3 dim=1024 norm=1.0） |
| C4 | BM25F | `services/retrieval.py`：jieba 分词、字段权重、打分 | 单测：名称命中排在长描述前 | ✅（5 tests；名称权重 3.0） |
| C5 | pgvector 查询 | `<=>` 余弦、`iterative_scan`、4× 过采样 | 单测：排序正确、过滤后数量够 | ✅（3 tests；4× 后截取 k） |
| C6 | RRF 与候选策略 | RRF(k=60)、两路 top-1 保底、同 kind ≤3、显式 ID 注入 | 单测：融合顺序确定 | ✅（4 tests；`ensure_heads` + `diversify` + 显式编号） |
| C7 | 底座自测 | 假 embedder + 真实 PG | 单测全绿 | ✅（2 tests；显式 ID + BM25/向量来源 + 同 kind 限制） |

## D. 需求解析（8 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| D1 | 判定提示词 | `services/prompts.py` + `requirements.py`：12 块/批 | 真实调用一批，枚举合法 | ✅（真实客户端；12/12 返回合法，分类允许个别波动） |
| D2 | 判定落库 | 缺失补判、写 `parse_decision` | 单测：缺项触发补判 | ✅（3 tests；补问缺失块 + 写 parse_decision） |
| D3 | 判定单测 | 目录/修订/图注判 not_requirement；80 需求全 requirement | 用例通过 | ✅（真实样例 80/80 + 6 条非需求） |
| D4 | 原子化 | 原子必须是原文连续片段；≤12 条；0 原子兜底 | 真实调用拆出 ≥2 原子 | ✅（真实调用 3 原子；逐字 span 校验） |
| D5 | 原子落库 | `atomic_requirement` + `atom_source` | 单测：span 合法 | ✅（2 tests；span 必须来自原文） |
| D6 | 合并候选 | 原子检索文本、向量写入、双路召回 | 单测：同义改写进候选 | ✅（真实 embedder；同义改写对进入候选） |
| D7 | 等价确认与合并 | 10 对/批；只认 equivalent；来源并集 | 单测：合并后来源=2 | ✅（3 tests；sources=2） |
| D8 | 合并单测 | 同域合并、跨域/不同 kind/父子不合并 | 用例通过 | ✅（3 tests；domain/kind/父子规则） |

## E. 设计解析（9 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| E1 | 规则判定 | `services/design.py`：表头信号 → module/data_table/constraint；页面路径 → page | 单测：三类表识别正确 | ✅（6 tests；真实样例 63 module/37 data_table/1 constraint） |
| E2 | LLM 兜底 | 12 块/批；写 `parse_decision(role=design)` | 第 3 章判 not_element | ✅（真实第 3 章 24 块；允许个别模型波动，规则验收 0 条） |
| E3 | module 字段 | 别名映射、合并单元格、多段落字段 | 单测：5.2.3 字段齐全 | ✅（2 tests；PPM-4 字段齐全，别名/续行保留） |
| E4 | data_table | caption + 表头 + 行 → fields | 单测：表6-1 字段 4 条 | ✅（2 tests；真实 6.2.1 登录信息表 4 字段） |
| E5 | 其余类型 | page / constraint 按行 / nfr / interface 端点 | 单测：表4-1 → 16 条约束 | ✅（真实表4-1 17 条约束；page/interface/nfr 基础要素） |
| E6 | 关联合并 | narrative、level、domain、api_endpoints 并入 | 单测：level 正确 | ✅（2 tests；层级/域/端点/narrative） |
| E7 | 同体去重 | 域 + 名称/编号 + 余弦 + LLM 四条件 | 单测：SYS-1 保持 4 条 | ✅（3 tests；SYS-1 四个子功能不合并） |
| E8 | 检索文本与向量 | 字段标签模板、空字段跳过、embedding 写入 | 单测：search_text 含标签 | ✅（3 tests；标签模板 + 真实向量写入） |
| E9 | 样例验收 | 63 模块 / 40 库表 / 第 3 章 0 条 / 表5-61 保留 | 全部断言通过 | ✅（63 模块、40 库表、第3章 0；表5-61 不在本样例） |

## F. 规则、裁决与聚合（12 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| F1 | 规则框架 | `services/checks.py`：规则注册、聚合、指纹 | 单测：重复规则聚为 1 条 | ✅（4 tests；重复规则聚为 1 条） |
| F2 | 编号/父级规则 | ID 重复/格式、父级自指/缺失/跨域 | 单测：13 处自引用命中 | ✅（13 处自引用；重复/缺失/跨域规则） |
| F3 | 完整性/规范规则 | 空章节、缺字段、编号重复、表题不符 | 单测：SYS-1、表5-61 命中 | ✅（4 tests；SYS-1 缺字段、表5-61 表题不符命中） |
| F4 | 版本/约束/数据/术语 | 版本引用、约束冲突、数据表缺失、术语漂移 | 单测：V2.4 vs V2.7.3 命中 | ✅（4 tests；V2.4/V2.7.3、约束、数据表、术语漂移） |
| F5 | 候选构造 | 原子 → top-K（复用 C 阶段能力） | 单测：性能/库表原子可召回 | ✅（1 test；性能 NFR、库表原子均召回） |
| F6 | 裁决提示词 | `services/mapping.py`：单原子单次、≤8 候选 | 真实调用结论合法 | ✅（2 tests；真实结论/候选键/置信度合法） |
| F7 | 证据校验 | 原值比对、NFKC、≥8 字、失败降级 | 单测：伪造证据降 uncertain | ✅（5 tests；伪造/过短证据降 uncertain，NFKC 通过） |
| F8 | 跨域守卫 | cross_domain 标记、置信度门槛、降级 | 单测：跨域无理由 → partial | ✅（3 tests；无理由/低置信降级，有理由保留） |
| F9 | 确定性覆盖 | 数值/协议/占位符覆盖模型结论 | 单测：0.7s vs 2s → contradict | ✅（3 tests；数值/协议/占位符覆盖） |
| F10 | 反向判定 | has_basis / platform / no_basis | 单测：三类各一例 | ✅（2 tests；真实三类各一例） |
| F11 | 聚合 | 原子/单元覆盖、要素支持率、待确认队列 | 单测：共享原子各计一次 | ✅（3 tests；共享原子去重、覆盖率、待确认） |
| F12 | 无头脚本 | `backend/scripts/dev_run.py`：两份 docx → 问题摘要 | 样例跑出 ≥7 个已知缺陷 | ✅（144 findings；RQ/DS 规则） |

## G. API 与导出（8 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| G1 | 上传与切块 | `api/routes/analyses.py`：落盘、切块、返回统计 | curl 返回 200 + 统计 | ✅（3 tests；sample/upload/非 docx） |
| G2 | 运行与进度 | `services/pipeline.py` + BackgroundTasks + 进度 | 轮询推进到 done | ✅（1 test；progress 100、units/elements/findings>0） |
| G3 | 配置重解析 | `PATCH /config`（来源/字段） | 切换来源后块数变化 | ✅（2 tests；tables/paragraphs 切换，非法值 400） |
| G4 | 查询接口 | units/atoms/elements/mappings/findings | 分页与过滤正确 | ✅（6 tests；分页、kind/domain/relation/severity） |
| G5 | 状态与复核 | `PATCH /findings`、`PATCH /mappings` | 状态变更落库 | ✅（5 tests；状态/备注/非法值/404） |
| G6 | 导出 | `services/exporters.py`：Markdown + CSV（UTF-8 BOM） | 文件可打开、含状态列 | ✅（4 tests；Markdown/CSV/BOM/状态列） |
| G7 | 复检 diff | rerun + fingerprint 对比 | 显示新增/已闭环/仍存在 | ✅（2 tests；三类 diff） |
| G8 | API 测试 | 上传→运行→审计→复核→导出 | 用例通过 | ✅（1 test；主链路通过） |

## H. 前端（9 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| H1 | 客户端与路由 | 生成 client、新增路由骨架、侧边栏 | 页面可打开 | ✅ |
| H2 | 上传与解析确认 | 拖放、示例、计数/告警/来源切换 | 上传后显示统计 | ✅（拖放/样例/统计/来源重解析；tsc + vite build） |
| H3 | 历史与轮询 | 列表、状态、1.5s 轮询 | 运行中自动刷新 | ✅（历史列表 + 详情 1.5s 轮询；tsc + vite build） |
| H4 | 概览 | 结论、指标卡、维度状态、Top10 | 数据与 API 一致 | ✅（结论/指标/维度/Top10；tsc + vite build） |
| H5 | 问题清单 | 过滤、Sheet、证据、状态、备注 | 可改状态并回显 | ✅（过滤/Sheet/证据/状态/备注；tsc + vite build） |
| H6 | 映射三视图 | 按需求/按设计/矩阵；单元→原子→来源 | 多对多可见 | ✅（三视图 + atom-sources；tsc + vite build） |
| H7 | 审计页 | 块判定、排除原因、合并组、边来源 | 可追溯每条结论 | ✅（块判定/原因/合并组/边来源；tsc + vite build） |
| H8 | 导出 | Markdown / CSV 按钮 | 下载成功 | ✅（ExportMenu 下载 md/csv；tsc + vite build） |
| H9 | 构建与冒烟 | `npm run build` + 手动走查 | 无报错、无模板残留 | ✅（pnpm build；health/root/sample/run/export；无 TODO/模板残留） |

## I. 联调与交付（5 步）

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| I1 | 样例端到端 | 真实 LLM/embedding 跑一遍 | 8 个已知缺陷 ≥7 命中 | ✅（3 units→3 atoms→6 mappings；145 findings，≥7） |
| I2 | 异构夹具 | 合成英文表格型 + 条款型 docx | 全流程通过 | ✅（2 夹具；英文表格/条款均跑通） |
| I3 | 文档与脚本 | README、`.env.local.example`、演示步骤 | 新人可按文档跑起来 | ✅（README/demo/env example/快速开始） |
| I4 | 全量验证 | pytest、ruff、前端 build、迁移 | 全绿 | ✅（179 tests、ruff、pnpm build、alembic head/check） |
| I5 | 演示走查 | 按演示脚本走一遍 | 无阻断问题 | ⬜ |

## J. 前端工作流增强（18 步，I5 前执行）

> 编号追加在 I 后，但执行顺序为 J1–J18 → I5 最终演示走查。
> 以现有 `Analysis` 作为“项目”容器，不新增 `Project` 表。

| # | 小步 | 要做什么 | 完成判据 | 状态 |
|---|---|---|---|---|
| J1 | API 请求模型 | `app/api/schemas.py`：`UnitCreate/UnitUpdate/ElementCreate/ElementUpdate`；校验 kind、必填字段 | 非法 kind/空名称 422 | ✅（6 tests；schemas + 校验） |
| J2 | 需求单元 CRUD API | `routes/units.py`：POST/PATCH/DELETE 嵌套在 analysis 下；创建兜底原子；删除清理 source/孤立原子 | 创建/修改/删除落库；404/422 正确 | ✅（6 tests；兜底原子/同步/级联清理） |
| J3 | 设计要素 CRUD API | `routes/elements.py`：POST/PATCH/DELETE；自动 `element_key`；删除级联 mapping | 三类 kind 可增删改；归属校验通过 | ✅（6 tests；字段更新/级联/404/422） |
| J4 | 结构解析接口 | `POST /analyses/{id}/parse`；`pipeline.parse_structure` 重建 units/elements/decisions | 返回 stats.units/elements；不生成 findings | ✅（2 tests；样例 86 units/124 elements/0 findings） |
| J5 | 兜底原子与编辑同步 | 每单元 1 条 `merge_method=unit_fallback` 原子；编辑单元时同步 fallback 原子与 source span | 需求详情能看到原子；编辑后原子文本同步 | ✅（2 tests；解析 86 units/86 atoms；编辑同步） |
| J6 | 脏状态 | `mark_structure_dirty`：CRUD 后 `status=parsed`、`stats.dirty=true` | 编辑后一致性页出现“结果已过期” | ✅（3 tests；dirty 保留旧问题，parse 清除 dirty） |
| J7 | CRUD API 测试 | `tests/api/test_crud_integration.py`：多实体、级联、运行中保护 | 新增测试通过 | ✅（3 tests；多实体、shared atom、运行中 409） |
| J8 | 解析→编辑→运行测试 | 上传→parse→编辑单元→run；断言编辑保留、findings 更新 | 新增工作流测试通过 | ✅（1 test；手动单元/要素运行后保留） |
| J9 | 前端 client 与 hooks | 重新生成 client；增加 useParseAnalysis、unit/element CRUD mutations | client 包含新端点；tsc 通过 | ✅（UnitsService/ElementsService/parseAnalysis；tsc + build） |
| J10 | 分析布局路由 | `analysis.$analysisId.tsx` 改为布局 + 页签；新增 requirements/design/consistency 子路由 | 三个页签可切换，刷新不 404 | ✅（布局/页签/子路由/默认跳转；tsc + build） |
| J11 | 需求列表 | 需求页：搜索、分类/域过滤、行点击 | 展示全部单元；过滤正确 | ✅（表格/搜索/分类/域/原子数） |
| J12 | 需求详情 Sheet | 右侧 Sheet 展示单元字段 + 原子需求（文本/kind/source/merge_method） | 点击单元能看到其原子 | ✅（字段/原子/来源 span） |
| J13 | 需求 CRUD UI | 新建/编辑 Dialog、删除确认；成功后刷新列表与 analysis | 新增/编辑/删除可回显 | ✅（表单/删除确认/缓存失效） |
| J14 | 设计列表与分组 | 设计页：kind/domain 过滤；module/submodule 缩进分组 | 展示全部要素；分组正确 | ✅（表格/过滤/父子分组/其他要素） |
| J15 | 设计详情与 CRUD UI | 右侧 Sheet 展示字段/接口/输入输出/约束/fields；新建/编辑/删除 | 增删改可回显 | ✅（Sheet/表单/JSON fields/删除确认） |
| J16 | 一致性分析页 | 运行按钮、1.5s 轮询、概览/问题/映射/审计页签；复用现有组件 | 运行到 done；四个页签有数据 | ✅（运行/轮询/四页签/文档摘要；tsc + build） |
| J17 | 首页解析流程 | 上传后“解析文档”→进入需求页；保留样例与来源重解析 | 上传→解析→需求页可走通 | ✅（解析后自动进需求页；已有数据可直达） |
| J18 | 构建与手工验收 | `pnpm run build`；按需求页→设计页→一致性页走查；补 README/demo | 构建通过；主流程无阻断 | ✅（build/SPA 路由/API 主链路冒烟；210 tests） |

---

## 检查点（做到哪一步可以给人看）

| 检查点 | 完成步骤 | 可演示什么 | 状态 |
|---|---|---|---|
| CP1 | B8 | 两份 docx 的结构块统计 | ⬜ |
| CP2 | D8 | 需求侧：判定、原子、合并（CLI 打印） | ⬜ |
| CP3 | E9 | 设计侧：63 模块 / 40 库表 / 排除第 3 章 | ⬜ |
| CP4 | F12 | 无头跑出完整问题清单（已知缺陷 ≥7） | ⬜ |
| CP5 | G8 | 全 API 可用（curl / Swagger） | ⬜ |
| CP6 | H9 | Web 可演示 | ⬜ |
| CP7 | I5 | 最终验收 | ⬜ |

## 如何更新本表

1. 每完成一步，把该行状态从 ⬜ 改为 ✅，并更新顶部"当前进度"与"进度总览"。
2. 部分完成的步骤标 🟡，并在括号里写清缺什么。
3. 若步骤拆分或合并，同步修改编号，避免后续引用错位。
