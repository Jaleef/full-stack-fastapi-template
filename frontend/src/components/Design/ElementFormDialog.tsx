import { useEffect, useState } from "react"

import type {
  DesignElement,
  DesignKind,
  ElementCreate,
  ElementUpdate,
} from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { useCreateElement, useUpdateElement } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

interface ElementFormDialogProps {
  analysisId: string
  open: boolean
  element?: DesignElement | null
  onOpenChange: (open: boolean) => void
  onSaved?: () => void
}

interface FormState {
  kind: DesignKind
  name: string
  code: string
  parent_code: string
  level: string
  domain: string
  section_no: string
  section_title: string
  caption: string
  description: string
  interface: string
  input: string
  output: string
  performance: string
  constraints: string
  test_points: string
  narrative: string
  fieldsJson: string
}

const KINDS: Array<[DesignKind, string]> = [
  ["module", "模块"],
  ["submodule", "子模块"],
  ["interface", "接口"],
  ["data_table", "数据表"],
  ["page", "页面"],
  ["algorithm", "算法"],
  ["constraint", "约束"],
  ["nfr", "非功能"],
]

function toForm(element?: DesignElement | null): FormState {
  return {
    kind: (element?.kind as DesignKind) ?? "module",
    name: element?.name ?? "",
    code: element?.code ?? "",
    parent_code: element?.parent_code ?? "",
    level: element?.level ?? "",
    domain: element?.domain ?? "",
    section_no: element?.section_no ?? "",
    section_title: element?.section_title ?? "",
    caption: element?.caption ?? "",
    description: element?.description ?? "",
    interface: element?.interface ?? "",
    input: element?.input ?? "",
    output: element?.output ?? "",
    performance: element?.performance ?? "",
    constraints: element?.constraints ?? "",
    test_points: element?.test_points ?? "",
    narrative: element?.narrative ?? "",
    fieldsJson: JSON.stringify(element?.fields ?? [], null, 2),
  }
}

export function ElementFormDialog({
  analysisId,
  open,
  element,
  onOpenChange,
  onSaved,
}: ElementFormDialogProps) {
  const [form, setForm] = useState<FormState>(toForm())
  const createMutation = useCreateElement()
  const updateMutation = useUpdateElement()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const editing = Boolean(element?.id)

  useEffect(() => {
    if (open) setForm(toForm(element))
  }, [open, element])

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((current) => ({ ...current, [key]: value }))
  }

  const submit = () => {
    if (!form.name.trim()) {
      showErrorToast("要素名称不能为空")
      return
    }

    let fields: Array<Record<string, unknown>>
    try {
      const parsed = JSON.parse(form.fieldsJson || "[]")
      if (!Array.isArray(parsed)) throw new Error("fields 必须是数组")
      fields = parsed
    } catch (error) {
      showErrorToast(
        error instanceof Error ? error.message : "fields JSON 格式错误",
      )
      return
    }

    const base = {
      kind: form.kind,
      name: form.name.trim(),
      code: form.code.trim() || null,
      parent_code: form.parent_code.trim() || null,
      level: form.level.trim() || null,
      domain: form.domain.trim() || null,
      section_no: form.section_no.trim() || null,
      section_title: form.section_title.trim() || null,
      caption: form.caption.trim() || null,
      description: form.description.trim() || null,
      interface: form.interface.trim() || null,
      input: form.input.trim() || null,
      output: form.output.trim() || null,
      performance: form.performance.trim() || null,
      constraints: form.constraints.trim() || null,
      test_points: form.test_points.trim() || null,
      narrative: form.narrative.trim() || null,
      fields,
      attributes: element?.attributes ?? {},
    }

    const options = {
      onSuccess: () => {
        showSuccessToast(editing ? "设计要素已更新" : "设计要素已创建")
        onOpenChange(false)
        onSaved?.()
      },
      onError: (error: unknown) =>
        showErrorToast(error instanceof Error ? error.message : "保存失败"),
    }

    if (editing && element?.id) {
      updateMutation.mutate(
        {
          analysisId,
          elementId: element.id,
          body: base as ElementUpdate,
        },
        options,
      )
    } else {
      createMutation.mutate(
        { analysisId, body: base as ElementCreate },
        options,
      )
    }
  }

  const busy = createMutation.isPending || updateMutation.isPending

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{editing ? "编辑设计要素" : "新建设计要素"}</DialogTitle>
          <DialogDescription>
            手工维护的模块、数据表、约束会参与后续一致性分析。
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 py-2 sm:grid-cols-2">
          <label htmlFor="element-kind" className="space-y-1 text-sm">
            <span className="font-medium">类型 *</span>
            <select
              id="element-kind"
              value={form.kind}
              onChange={(event) =>
                update("kind", event.target.value as DesignKind)
              }
              disabled={busy}
              className="h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
            >
              {KINDS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label htmlFor="element-name" className="space-y-1 text-sm">
            <span className="font-medium">名称 *</span>
            <Input
              id="element-name"
              value={form.name}
              onChange={(event) => update("name", event.target.value)}
              disabled={busy}
            />
          </label>
          <label htmlFor="element-code" className="space-y-1 text-sm">
            <span className="font-medium">编号</span>
            <Input
              id="element-code"
              value={form.code}
              onChange={(event) => update("code", event.target.value)}
              placeholder="MOD-1"
              disabled={busy}
            />
          </label>
          <label htmlFor="element-parent" className="space-y-1 text-sm">
            <span className="font-medium">父模块编号</span>
            <Input
              id="element-parent"
              value={form.parent_code}
              onChange={(event) => update("parent_code", event.target.value)}
              placeholder="SYS-1"
              disabled={busy}
            />
          </label>
          <label htmlFor="element-domain" className="space-y-1 text-sm">
            <span className="font-medium">域</span>
            <Input
              id="element-domain"
              value={form.domain}
              onChange={(event) => update("domain", event.target.value)}
              disabled={busy}
            />
          </label>
          <label htmlFor="element-level" className="space-y-1 text-sm">
            <span className="font-medium">层级</span>
            <Input
              id="element-level"
              value={form.level}
              onChange={(event) => update("level", event.target.value)}
              placeholder="部件级"
              disabled={busy}
            />
          </label>
          <label htmlFor="element-section-no" className="space-y-1 text-sm">
            <span className="font-medium">章节号</span>
            <Input
              id="element-section-no"
              value={form.section_no}
              onChange={(event) => update("section_no", event.target.value)}
              disabled={busy}
            />
          </label>
          <label htmlFor="element-section-title" className="space-y-1 text-sm">
            <span className="font-medium">章节标题</span>
            <Input
              id="element-section-title"
              value={form.section_title}
              onChange={(event) => update("section_title", event.target.value)}
              disabled={busy}
            />
          </label>
          <label
            htmlFor="element-caption"
            className="space-y-1 text-sm sm:col-span-2"
          >
            <span className="font-medium">表题</span>
            <Input
              id="element-caption"
              value={form.caption}
              onChange={(event) => update("caption", event.target.value)}
              disabled={busy}
            />
          </label>
          <label
            htmlFor="element-description"
            className="space-y-1 text-sm sm:col-span-2"
          >
            <span className="font-medium">描述</span>
            <textarea
              id="element-description"
              value={form.description}
              onChange={(event) => update("description", event.target.value)}
              rows={4}
              disabled={busy}
              className="w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm"
            />
          </label>
          <label htmlFor="element-interface" className="space-y-1 text-sm">
            <span className="font-medium">接口</span>
            <Input
              id="element-interface"
              value={form.interface}
              onChange={(event) => update("interface", event.target.value)}
              disabled={busy}
            />
          </label>
          <label htmlFor="element-input" className="space-y-1 text-sm">
            <span className="font-medium">输入</span>
            <Input
              id="element-input"
              value={form.input}
              onChange={(event) => update("input", event.target.value)}
              disabled={busy}
            />
          </label>
          <label htmlFor="element-output" className="space-y-1 text-sm">
            <span className="font-medium">输出</span>
            <Input
              id="element-output"
              value={form.output}
              onChange={(event) => update("output", event.target.value)}
              disabled={busy}
            />
          </label>
          <label htmlFor="element-performance" className="space-y-1 text-sm">
            <span className="font-medium">性能</span>
            <Input
              id="element-performance"
              value={form.performance}
              onChange={(event) => update("performance", event.target.value)}
              disabled={busy}
            />
          </label>
          <label
            htmlFor="element-constraints"
            className="space-y-1 text-sm sm:col-span-2"
          >
            <span className="font-medium">约束</span>
            <Input
              id="element-constraints"
              value={form.constraints}
              onChange={(event) => update("constraints", event.target.value)}
              disabled={busy}
            />
          </label>
          <label
            htmlFor="element-test-points"
            className="space-y-1 text-sm sm:col-span-2"
          >
            <span className="font-medium">测试要点</span>
            <Input
              id="element-test-points"
              value={form.test_points}
              onChange={(event) => update("test_points", event.target.value)}
              disabled={busy}
            />
          </label>
          <label
            htmlFor="element-fields"
            className="space-y-1 text-sm sm:col-span-2"
          >
            <span className="font-medium">字段 JSON</span>
            <textarea
              id="element-fields"
              value={form.fieldsJson}
              onChange={(event) => update("fieldsJson", event.target.value)}
              rows={5}
              disabled={busy}
              className="w-full rounded-md border border-input bg-transparent px-3 py-2 font-mono text-xs"
              placeholder='[{"name":"id","type":"int","meaning":"主键"}]'
            />
          </label>
        </div>

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={busy}
          >
            取消
          </Button>
          <Button type="button" onClick={submit} disabled={busy}>
            {busy ? "保存中..." : "保存"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
