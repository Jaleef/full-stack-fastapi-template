import { useEffect, useState } from "react"

import type {
  RequirementUnit,
  UnitCreate,
  UnitUpdate,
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
import { useCreateUnit, useUpdateUnit } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

interface UnitFormDialogProps {
  analysisId: string
  open: boolean
  unit?: RequirementUnit | null
  onOpenChange: (open: boolean) => void
  onSaved?: () => void
}

interface FormState {
  external_id: string
  parent_external_id: string
  title: string
  description: string
  category: string
  domain: string
  section_no: string
  section_title: string
  is_container: boolean
}

const EMPTY_FORM: FormState = {
  external_id: "",
  parent_external_id: "",
  title: "",
  description: "",
  category: "functional",
  domain: "",
  section_no: "",
  section_title: "",
  is_container: false,
}

const CATEGORIES = [
  ["functional", "功能"],
  ["performance", "性能"],
  ["interface", "接口"],
  ["data", "数据"],
  ["security", "安全"],
  ["ui", "界面"],
  ["constraint", "约束"],
  ["other", "其他"],
] as const

function toForm(unit?: RequirementUnit | null): FormState {
  if (!unit) return EMPTY_FORM
  return {
    external_id: unit.external_id ?? "",
    parent_external_id: unit.parent_external_id ?? "",
    title: unit.title ?? "",
    description: unit.description ?? "",
    category: unit.category ?? "other",
    domain: unit.domain ?? "",
    section_no: unit.section_no ?? "",
    section_title: unit.section_title ?? "",
    is_container: Boolean(unit.is_container),
  }
}

export function UnitFormDialog({
  analysisId,
  open,
  unit,
  onOpenChange,
  onSaved,
}: UnitFormDialogProps) {
  const [form, setForm] = useState<FormState>(EMPTY_FORM)
  const createMutation = useCreateUnit()
  const updateMutation = useUpdateUnit()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const editing = Boolean(unit?.id)

  useEffect(() => {
    if (open) setForm(toForm(unit))
  }, [open, unit])

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((current) => ({ ...current, [key]: value }))
  }

  const submit = () => {
    const description = form.description.trim()
    if (!description) {
      showErrorToast("需求描述不能为空")
      return
    }

    const base = {
      external_id: form.external_id.trim() || null,
      parent_external_id: form.parent_external_id.trim() || null,
      title: form.title.trim() || null,
      description,
      category: form.category || null,
      domain: form.domain.trim() || null,
      section_no: form.section_no.trim() || null,
      section_title: form.section_title.trim() || null,
      is_container: form.is_container,
    }

    const options = {
      onSuccess: () => {
        showSuccessToast(editing ? "需求单元已更新" : "需求单元已创建")
        onOpenChange(false)
        onSaved?.()
      },
      onError: (error: unknown) =>
        showErrorToast(error instanceof Error ? error.message : "保存失败"),
    }

    if (editing && unit?.id) {
      updateMutation.mutate(
        {
          analysisId,
          unitId: unit.id,
          body: base as UnitUpdate,
        },
        options,
      )
    } else {
      createMutation.mutate({ analysisId, body: base as UnitCreate }, options)
    }
  }

  const busy = createMutation.isPending || updateMutation.isPending

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{editing ? "编辑需求单元" : "新建需求单元"}</DialogTitle>
          <DialogDescription>
            手工维护的需求单元会参与后续一致性分析。
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 py-2 sm:grid-cols-2">
          <label htmlFor="unit-external-id" className="space-y-1 text-sm">
            <span className="font-medium">需求编号</span>
            <Input
              id="unit-external-id"
              value={form.external_id}
              onChange={(event) => update("external_id", event.target.value)}
              placeholder="REQ-001"
              disabled={busy}
            />
          </label>
          <label htmlFor="unit-parent-id" className="space-y-1 text-sm">
            <span className="font-medium">父需求编号</span>
            <Input
              id="unit-parent-id"
              value={form.parent_external_id}
              onChange={(event) =>
                update("parent_external_id", event.target.value)
              }
              placeholder="可选"
              disabled={busy}
            />
          </label>
          <label
            htmlFor="unit-title"
            className="space-y-1 text-sm sm:col-span-2"
          >
            <span className="font-medium">标题</span>
            <Input
              id="unit-title"
              value={form.title}
              onChange={(event) => update("title", event.target.value)}
              placeholder="登录需求"
              disabled={busy}
            />
          </label>
          <label htmlFor="unit-category" className="space-y-1 text-sm">
            <span className="font-medium">分类</span>
            <select
              id="unit-category"
              value={form.category}
              onChange={(event) => update("category", event.target.value)}
              disabled={busy}
              className="h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
            >
              {CATEGORIES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label htmlFor="unit-domain" className="space-y-1 text-sm">
            <span className="font-medium">域</span>
            <Input
              id="unit-domain"
              value={form.domain}
              onChange={(event) => update("domain", event.target.value)}
              placeholder="平台 / 降水仪"
              disabled={busy}
            />
          </label>
          <label htmlFor="unit-section-no" className="space-y-1 text-sm">
            <span className="font-medium">章节号</span>
            <Input
              id="unit-section-no"
              value={form.section_no}
              onChange={(event) => update("section_no", event.target.value)}
              placeholder="3.1"
              disabled={busy}
            />
          </label>
          <label htmlFor="unit-section-title" className="space-y-1 text-sm">
            <span className="font-medium">章节标题</span>
            <Input
              id="unit-section-title"
              value={form.section_title}
              onChange={(event) => update("section_title", event.target.value)}
              placeholder="登录"
              disabled={busy}
            />
          </label>
          <label
            htmlFor="unit-description"
            className="space-y-1 text-sm sm:col-span-2"
          >
            <span className="font-medium">需求描述 *</span>
            <textarea
              id="unit-description"
              value={form.description}
              onChange={(event) => update("description", event.target.value)}
              rows={5}
              disabled={busy}
              className="w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm"
              placeholder="系统应支持……"
            />
          </label>
          <label className="flex items-center gap-2 text-sm sm:col-span-2">
            <input
              type="checkbox"
              checked={form.is_container}
              onChange={(event) => update("is_container", event.target.checked)}
              disabled={busy}
            />
            作为容器单元（父级综述，不单独计分）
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
