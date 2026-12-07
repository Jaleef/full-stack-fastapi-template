# 重新解析快照恢复与页面静默更新 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 点击"重新解析"后页面自动轮询进度并实时显示新数据；取消解析后把结构数据与一致性结果完整恢复到解析前。

**Architecture:** 三个解析接口改为"置为解析中 → 交给后台任务 → 立即返回"；`parse_structure` 在清理前按 scope 做内存快照，被取消时清掉半成品并按外键顺序写回快照、恢复解析前 stats；前端解析 hook 把返回对象写入缓存以触发轮询，页面提示改由状态变化驱动。

**Tech Stack:** FastAPI、SQLModel、PostgreSQL、Alembic、pytest、React 19、TanStack Query v5、TypeScript。

## Global Constraints

- 后端命令一律在 `backend/` 下执行：测试 `uv run pytest -q`，静态检查 `uv run ruff check app tests scripts`。
- 前端命令在 `frontend/` 下执行：类型检查 `pnpm exec tsc -p tsconfig.build.json --noEmit`。仓库没有前端自动化测试，前端改动只做类型检查 + 手动验证。
- 测试只连接 `TEST_DATABASE_URL` 指向的独立库；`backend/tests/api/conftest.py` 的 autouse fixture 已关闭 LLM 与 embedding。
- 注释与用户可见文案使用中文。
- 不静默降级：外部依赖不可用时让分析失败，不产出半成品结论。
- 解析接口改后台任务后，所有调用解析接口的测试都必须轮询等待 `status` 离开 `running`，不能直接断言响应体。
- `frontend/src/routes/_layout/analysis.$analysisId.*.tsx` 文件名含 `$`，`read`/`grep`/`edit` 工具会被权限规则拒绝；如需修改，用脚本做精确替换（读入时 `newline=""`，逐处校验命中次数为 1）。

---

## File Structure

| 文件 | 责任 |
|---|---|
| `backend/app/services/pipeline.py` | 解析流水线；本计划新增 `_snapshot_parse_scope`、`_restore_parse_scope`、`parse_structure_task`，并改写 `parse_structure` 的取消分支 |
| `backend/app/api/routes/analyses.py` | 三个解析接口改为后台任务（新增 `_start_parse` 辅助函数） |
| `backend/tests/api/test_parse.py` | 现有解析测试改为轮询等待 |
| `backend/tests/api/test_parse_background.py`（新建） | 接口立即返回、运行中 409、快照往返、取消恢复端到端 |
| `frontend/src/hooks/useAnalysis.ts` | 三个解析 hook 成功后写入 `["analysis", id]` 缓存 |
| `frontend/src/components/Requirements/RequirementsPage.tsx` | 提示改为"解析已开始"，完成/停止提示由状态变化触发 |
| `frontend/src/components/Design/DesignPage.tsx` | 同上 |

---

### Task 1: 解析接口改为后台任务

**Files:**
- Modify: `backend/app/services/pipeline.py`（新增 `parse_structure_task`）
- Modify: `backend/app/api/routes/analyses.py`（新增 `_start_parse`，改写三个解析接口）
- Modify: `backend/tests/api/test_parse.py`（现有测试改轮询）
- Create: `backend/tests/api/test_parse_background.py`

**Interfaces:**
- Consumes: 现有 `parse_structure(session, analysis_id, scope="all") -> Analysis`、`SessionDep`、`BackgroundTasks`。
- Produces: `parse_structure_task(analysis_id: uuid.UUID, scope: str = "all", bind=None) -> None`；`analyses._start_parse(session, analysis_id, scope, background_tasks) -> Analysis`。

- [ ] **Step 1: 写失败测试**

新建 `backend/tests/api/test_parse_background.py`：

```python
"""解析接口后台化测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.core.config import settings
from app.services import pipeline


def _wait_until_settled(client: TestClient, analysis_id: str) -> dict:
    """轮询到分析离开 running。"""
    status = client.get(f"/api/v1/analyses/{analysis_id}").json()
    for _ in range(240):
        if status["status"] != "running":
            break
        time.sleep(0.5)
        status = client.get(f"/api/v1/analyses/{analysis_id}").json()
    return status


def test_parse_returns_immediately(client: TestClient, tmp_path) -> None:
    """解析接口应立即返回 running + parsing，并在后台跑到 parsed。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    response = client.post(f"/api/v1/analyses/{analysis_id}/parse")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "running"
    assert body["stats"]["parsing"] is True

    settled = _wait_until_settled(client, analysis_id)
    assert settled["status"] == "parsed"
    assert settled["stats"]["parsing"] is False


def test_parse_rejects_when_running(
    client: TestClient,
    tmp_path,
    monkeypatch,
) -> None:
    """解析运行中再次调用应返回 409。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    original = pipeline._load_blocks

    def slow_load_blocks(session, analysis):
        time.sleep(1.0)
        return original(session, analysis)

    monkeypatch.setattr(pipeline, "_load_blocks", slow_load_blocks)

    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    second = client.post(f"/api/v1/analyses/{analysis_id}/parse")

    assert second.status_code == 409
    _wait_until_settled(client, analysis_id)
```

同时改 `backend/tests/api/test_parse.py`：把 `test_parse_creates_units_and_elements_without_findings` 中"直接断言响应体"的部分改为先轮询。在该文件顶部加入：

```python
import time
```

并把

```python
    response = client.post(f"/api/v1/analyses/{created['id']}/parse")

    assert response.status_code == 200
    analysis = response.json()
    assert analysis["status"] == "parsed"
    assert analysis["progress"] == 100
```

替换为

```python
    response = client.post(f"/api/v1/analyses/{created['id']}/parse")

    assert response.status_code == 200
    assert response.json()["status"] == "running"
    analysis = response.json()
    for _ in range(240):
        if analysis["status"] != "running":
            break
        time.sleep(0.5)
        analysis = client.get(f"/api/v1/analyses/{created['id']}").json()

    assert analysis["status"] == "parsed"
    assert analysis["progress"] == 100
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/api/test_parse_background.py tests/api/test_parse.py -q`
Expected: FAIL —— `test_parse_returns_immediately` 断言 `body["status"] == "running"` 失败（当前同步返回 `parsed`），`test_parse_rejects_when_running` 失败（当前解析完成后才返回，不报 409）。

- [ ] **Step 3: 新增后台任务入口**

在 `backend/app/services/pipeline.py` 中 `run_pipeline_task` 之后追加：

```python
def parse_structure_task(
    analysis_id: uuid.UUID,
    scope: str = "all",
    bind=None,
) -> None:
    """BackgroundTasks 入口：使用独立数据库会话执行结构解析。"""
    with Session(bind or engine) as session:
        parse_structure(session, analysis_id, scope)
```

- [ ] **Step 4: 改写三个解析接口**

在 `backend/app/api/routes/analyses.py` 中：

1. 导入处把 `parse_structure` 换成 `parse_structure_task`：

```python
from app.services.pipeline import (
    parse_structure_task,
    rerun_pipeline_task,
    run_pipeline_task,
    validate_run_ready,
)
```

2. 在 `@router.post("/{analysis_id}/parse", response_model=Analysis)` 之前插入辅助函数，并改写三个接口：

```python
def _start_parse(
    session: SessionDep,
    analysis_id: uuid.UUID,
    scope: str,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """置为解析中并交给后台任务，立即返回。"""
    analysis = session.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="分析不存在")
    if analysis.status == "running":
        raise HTTPException(status_code=409, detail="分析正在运行")

    stats = dict(analysis.stats or {})
    stats["parsing"] = True
    stats["cancel_requested"] = False
    stats["cancelled"] = False
    analysis.stats = stats
    analysis.status = "running"
    analysis.progress = 0
    analysis.stage = "queued"
    analysis.error = None
    analysis.finished_at = None
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    background_tasks.add_task(
        parse_structure_task,
        analysis.id,
        scope,
        session.get_bind(),
    )
    return analysis


@router.post("/{analysis_id}/parse", response_model=Analysis)
def parse_analysis(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """在后台解析文档结构，生成需求单元与设计要素。"""
    return _start_parse(session, analysis_id, "all", background_tasks)


@router.post("/{analysis_id}/parse/requirements", response_model=Analysis)
def parse_requirements(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """在后台只重新解析需求单元与原子，保留设计要素。"""
    return _start_parse(session, analysis_id, "requirements", background_tasks)


@router.post("/{analysis_id}/parse/design", response_model=Analysis)
def parse_design(
    session: SessionDep,
    analysis_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> Analysis:
    """在后台只重新解析设计要素，保留需求单元与原子。"""
    return _start_parse(session, analysis_id, "design", background_tasks)
```

- [ ] **Step 5: 运行测试确认通过**

Run: `cd backend; uv run pytest tests/api/test_parse_background.py tests/api/test_parse.py -q`
Expected: PASS（5 个用例全绿）。

- [ ] **Step 6: 静态检查并提交**

Run: `cd backend; uv run ruff check app tests`
Expected: All checks passed!

```bash
git add backend/app/services/pipeline.py backend/app/api/routes/analyses.py backend/tests/api/test_parse.py backend/tests/api/test_parse_background.py
git commit -m "feat: 解析接口改为后台任务并立即返回"
```

---

### Task 2: 解析快照与取消恢复

**Files:**
- Modify: `backend/app/services/pipeline.py`（新增 `_snapshot_parse_scope`、`_restore_parse_scope`；`parse_structure` 清理前取快照、取消分支改为恢复）
- Modify: `backend/tests/api/test_parse_background.py`（新增往返与端到端用例）

**Interfaces:**
- Consumes: `_clear_results`、`_clear_requirement_results`、`_clear_design_results`、`AnalysisCancelled`、`parse_structure` 内的 `previous_stats` 与 `run_id`。
- Produces: `_snapshot_parse_scope(session, analysis_id, scope) -> dict[str, list[dict[str, Any]]]`、`_restore_parse_scope(session, analysis_id, scope, snapshot) -> None`。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/api/test_parse_background.py` 顶部补充导入：

```python
from sqlmodel import Session, select

from app.models import (
    Analysis,
    AtomicRequirement,
    AtomSource,
    Finding,
    ParseDecision,
    RequirementUnit,
)
from app.services.pipeline import (
    _clear_requirement_results,
    _restore_parse_scope,
    _snapshot_parse_scope,
)
```

在文件末尾追加：

```python
def test_snapshot_restore_roundtrip_requirements(session: Session) -> None:
    """需求范围快照能原样写回。"""
    analysis = Analysis(title="快照往返", status="parsed", stats={})
    session.add(analysis)
    session.commit()
    session.refresh(analysis)

    unit = RequirementUnit(
        analysis_id=analysis.id,
        unit_key="REQ-001",
        raw_text="原文",
    )
    session.add(unit)
    session.commit()
    session.refresh(unit)

    atom = AtomicRequirement(
        analysis_id=analysis.id,
        text="原子断言",
        kind="功能",
    )
    session.add(atom)
    session.commit()
    session.refresh(atom)

    source = AtomSource(unit_id=unit.id, atom_id=atom.id, seq=0)
    finding = Finding(
        analysis_id=analysis.id,
        code="RQ-ID-DUPLICATE",
        dimension="traceability",
        severity="major",
        title="编号重复",
    )
    decision = ParseDecision(
        analysis_id=analysis.id,
        role="requirements",
        block_index=1,
        text="块文本",
        verdict="requirement",
    )
    session.add_all([source, finding, decision])
    session.commit()
    unit_id, atom_id, finding_id = unit.id, atom.id, finding.id

    snapshot = _snapshot_parse_scope(session, analysis.id, "requirements")
    _clear_requirement_results(session, analysis.id)
    assert (
        session.exec(
            select(RequirementUnit).where(
                RequirementUnit.analysis_id == analysis.id
            )
        ).all()
        == []
    )

    _restore_parse_scope(session, analysis.id, "requirements", snapshot)

    units = session.exec(
        select(RequirementUnit).where(RequirementUnit.analysis_id == analysis.id)
    ).all()
    atoms = session.exec(
        select(AtomicRequirement).where(
            AtomicRequirement.analysis_id == analysis.id
        )
    ).all()
    findings = session.exec(
        select(Finding).where(Finding.analysis_id == analysis.id)
    ).all()
    assert [item.id for item in units] == [unit_id]
    assert [item.id for item in atoms] == [atom_id]
    assert [item.id for item in findings] == [finding_id]
    assert atoms[0].text == "原子断言"


def test_cancel_reparse_restores_previous_data(
    client: TestClient,
    tmp_path,
    monkeypatch,
) -> None:
    """取消重新解析后，结构数据与一致性结果应与解析前完全一致。"""
    settings.DATA_DIR = tmp_path
    created = client.post("/api/v1/analyses/sample").json()
    analysis_id = created["id"]

    assert client.post(f"/api/v1/analyses/{analysis_id}/parse").status_code == 200
    assert _wait_until_settled(client, analysis_id)["status"] == "parsed"
    assert client.post(f"/api/v1/analyses/{analysis_id}/run").status_code == 200
    assert _wait_until_settled(client, analysis_id)["status"] == "done"

    def ids(path: str) -> set[str]:
        return {
            item["id"]
            for item in client.get(
                f"/api/v1/analyses/{analysis_id}/{path}?limit=1000"
            ).json()
        }

    paths = ("units", "atoms", "elements", "findings", "mappings", "parse-decisions")
    before = {path: ids(path) for path in paths}
    assert before["units"] and before["elements"] and before["findings"]

    original = pipeline._load_blocks

    def load_blocks_then_request_cancel(session, analysis):
        with Session(session.get_bind()) as other:
            row = other.get(Analysis, analysis.id)
            stats = dict(row.stats or {})
            stats["cancel_requested"] = True
            row.stats = stats
            other.add(row)
            other.commit()
        return original(session, analysis)

    monkeypatch.setattr(
        pipeline, "_load_blocks", load_blocks_then_request_cancel
    )

    assert (
        client.post(f"/api/v1/analyses/{analysis_id}/parse/requirements").status_code
        == 200
    )
    stopped = _wait_until_settled(client, analysis_id)

    assert stopped["status"] == "cancelled"
    assert stopped["stats"]["parsing"] is False
    assert stopped["stats"]["structure_parsed"] is True
    after = {path: ids(path) for path in paths}
    assert after == before
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/api/test_parse_background.py -q`
Expected: FAIL —— `ImportError: cannot import name '_snapshot_parse_scope'`。

- [ ] **Step 3: 新增快照与恢复函数**

在 `backend/app/services/pipeline.py` 中 `_restore_consistency_results` 之后追加：

```python
_PARSE_RESTORE_ORDER = (
    RequirementUnit,
    AtomicRequirement,
    AtomSource,
    DesignElement,
    AtomMapping,
    Finding,
    ParseDecision,
)


def _snapshot_parse_scope(
    session: Session,
    analysis_id: uuid.UUID,
    scope: str,
) -> dict[str, list[dict[str, Any]]]:
    """按解析范围把即将被清理的行读成字典快照。"""
    snapshot: dict[str, list[dict[str, Any]]] = {}

    def take(model, statement) -> None:
        snapshot[model.__name__] = [
            row.model_dump() for row in session.exec(statement).all()
        ]

    if scope in {"all", "requirements"}:
        take(
            RequirementUnit,
            select(RequirementUnit).where(
                RequirementUnit.analysis_id == analysis_id
            ),
        )
        take(
            AtomicRequirement,
            select(AtomicRequirement).where(
                AtomicRequirement.analysis_id == analysis_id
            ),
        )
        unit_ids = select(RequirementUnit.id).where(
            RequirementUnit.analysis_id == analysis_id
        )
        take(AtomSource, select(AtomSource).where(AtomSource.unit_id.in_(unit_ids)))
    if scope in {"all", "design"}:
        take(
            DesignElement,
            select(DesignElement).where(
                DesignElement.analysis_id == analysis_id
            ),
        )

    take(Finding, select(Finding).where(Finding.analysis_id == analysis_id))
    take(AtomMapping, select(AtomMapping).where(AtomMapping.analysis_id == analysis_id))

    decision_statement = select(ParseDecision).where(
        ParseDecision.analysis_id == analysis_id
    )
    if scope == "requirements":
        decision_statement = decision_statement.where(
            ParseDecision.role == "requirements"
        )
    elif scope == "design":
        decision_statement = decision_statement.where(
            ParseDecision.role == "design"
        )
    take(ParseDecision, decision_statement)
    return snapshot


def _restore_parse_scope(
    session: Session,
    analysis_id: uuid.UUID,
    scope: str,
    snapshot: dict[str, list[dict[str, Any]]],
) -> None:
    """取消解析后把快照按外键顺序写回。"""
    if scope == "requirements":
        _clear_requirement_results(session, analysis_id)
    elif scope == "design":
        _clear_design_results(session, analysis_id)
    else:
        _clear_results(session, analysis_id)

    for model in _PARSE_RESTORE_ORDER:
        rows = snapshot.get(model.__name__, [])
        if rows:
            session.add_all([model(**row) for row in rows])
    session.commit()
```

- [ ] **Step 4: 在 parse_structure 中取快照并改写取消分支**

把 `parse_structure` 中

```python
    try:
        _check_cancelled(session, analysis_id, run_id)
        _update(session, analysis, 5, "clear")
        if scope == "requirements":
```

替换为

```python
    try:
        _check_cancelled(session, analysis_id, run_id)
        _update(session, analysis, 5, "clear")
        previous_results = _snapshot_parse_scope(session, analysis_id, scope)
        if scope == "requirements":
```

再把取消分支

```python
    except AnalysisCancelled:
        session.rollback()
        analysis = session.get(Analysis, analysis_id)
        if analysis is not None:
            stats = dict(analysis.stats or {})
            if stats.get("parse_run_id") not in (None, run_id):
                return analysis
            stats["cancelled"] = True
            stats["cancel_requested"] = False
            stats["structure_parsed"] = False
            stats["parsing"] = False
            analysis.stats = stats
            analysis.status = "cancelled"
            analysis.stage = "cancelled"
            analysis.error = "用户已停止解析"
            analysis.finished_at = datetime.now(UTC)
            session.add(analysis)
            session.commit()
            session.refresh(analysis)
            return analysis
        raise
```

替换为

```python
    except AnalysisCancelled:
        session.rollback()
        analysis = session.get(Analysis, analysis_id)
        if analysis is not None:
            current = dict(analysis.stats or {})
            if current.get("parse_run_id") not in (None, run_id):
                return analysis
            _restore_parse_scope(session, analysis_id, scope, previous_results)
            analysis = session.get(Analysis, analysis_id)
            analysis.stats = {
                **previous_stats,
                "parsing": False,
                "cancelled": True,
                "cancel_requested": False,
            }
            analysis.status = "cancelled"
            analysis.stage = "cancelled"
            analysis.error = "已停止解析，已恢复上一次解析结果"
            analysis.finished_at = datetime.now(UTC)
            session.add(analysis)
            session.commit()
            session.refresh(analysis)
            return analysis
        raise
```

- [ ] **Step 5: 运行测试确认通过**

Run: `cd backend; uv run pytest tests/api/test_parse_background.py tests/api/test_parse.py -q`
Expected: PASS（7 个用例全绿，含端到端取消恢复）。

- [ ] **Step 6: 静态检查并提交**

Run: `cd backend; uv run ruff check app tests`
Expected: All checks passed!

```bash
git add backend/app/services/pipeline.py backend/tests/api/test_parse_background.py
git commit -m "feat: 取消重新解析时恢复解析前的数据快照"
```

---

### Task 3: 前端点击后立即轮询并实时更新

**Files:**
- Modify: `frontend/src/hooks/useAnalysis.ts`（三个解析 hook 的 `onSuccess`）
- Modify: `frontend/src/components/Requirements/RequirementsPage.tsx`
- Modify: `frontend/src/components/Design/DesignPage.tsx`

**Interfaces:**
- Consumes: 后端解析接口现在立即返回 `status="running"`、`stats.parsing=true` 的分析对象；`useAnalysisResultRefresh`（布局路由已挂载）在 running → 非 running 时刷新数据。
- Produces: 无新增导出。

- [ ] **Step 1: 三个解析 hook 写入缓存**

在 `frontend/src/hooks/useAnalysis.ts` 中，把 `useParseAnalysis`、`useParseRequirements`、`useParseDesign` 的 `onSuccess` 统一改为：

```ts
    onSuccess: (data) => {
      if (data?.id) {
        // 后端已置为 running + parsing：立刻写进缓存，
        // 顶部进度条与列表随即开始轮询，无需刷新浏览器。
        queryClient.setQueryData(["analysis", data.id], data)
        invalidateAnalysisData(queryClient, data.id)
      }
    },
```

- [ ] **Step 2: 两个页面的提示改由状态变化驱动**

在 `RequirementsPage.tsx` 与 `DesignPage.tsx` 中：

1. `import { useEffect, useMemo, useState } from "react"` 改为 `import { useEffect, useMemo, useRef, useState } from "react"`（DesignPage 需补 `useEffect`、`useRef` 导入）。
2. 把 `parse` 中的 `onSuccess` 改为只提示开始：

```ts
    parseMutation.mutate(analysisId, {
      onSuccess: () => showSuccessToast("解析已开始"),
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "解析失败"),
    })
```

3. 在组件内（`parsing` 定义之后）加入完成/停止提示：

```ts
  const wasParsing = useRef(false)
  useEffect(() => {
    if (parsing) {
      wasParsing.current = true
      return
    }
    if (!wasParsing.current) return
    wasParsing.current = false
    if (analysis?.status === "cancelled") {
      showSuccessToast("解析已停止，已恢复上一次的结果")
    } else if (analysis?.status === "parsed") {
      showSuccessToast("结构解析完成")
    }
  }, [parsing, analysis?.status])
```

- [ ] **Step 3: 类型检查**

Run: `cd frontend; pnpm exec tsc -p tsconfig.build.json --noEmit`
Expected: 无输出、退出码 0。

- [ ] **Step 4: 提交**

```bash
git add frontend/src/hooks/useAnalysis.ts frontend/src/components/Requirements/RequirementsPage.tsx frontend/src/components/Design/DesignPage.tsx
git commit -m "feat: 重新解析后页面自动轮询进度并实时更新列表"
```

---

### Task 4: 回归验证

**Files:** 无代码改动。

- [ ] **Step 1: 后端全量测试**

Run: `cd backend; uv run pytest tests/api -q`
Expected: 全部通过（当前基线 73 个 + 本计划新增 3 个）。

- [ ] **Step 2: 后端静态检查**

Run: `cd backend; uv run ruff check app tests scripts`
Expected: All checks passed!

- [ ] **Step 3: 前端类型检查**

Run: `cd frontend; pnpm exec tsc -p tsconfig.build.json --noEmit`
Expected: 无输出、退出码 0。

- [ ] **Step 4: 手动验证清单（交给用户）**

1. 打开需求单元页点"重新解析"：顶部进度条立刻开始推进，列表实时增长，无需刷新浏览器。
2. 解析中点"停止解析"：列表回到解析前的内容，问题/映射页数据也仍在。
3. 设计要素页重复 1、2。
4. 工作台"解析文档"（全量）同样表现。

---

## Self-Review

- **Spec coverage**：后台任务（Task 1）、快照与取消恢复（Task 2）、前端轮询与提示（Task 3）、回归（Task 4），与设计文档逐节对应。
- **Placeholder scan**：无 TBD/TODO；每个代码步骤都给出完整代码。
- **Type consistency**：`_snapshot_parse_scope` / `_restore_parse_scope` 在 Task 2 的测试与实现中使用同一签名；`parse_structure_task` 在 Task 1 定义并在同任务被接口引用。
