import { MousePointerClick } from "lucide-react"

import type { AtomicRequirement, RequirementUnit } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import type { AtomSource } from "@/hooks/useAnalysis"
import { requirementCategoryLabel, requirementUnitNumber } from "@/lib/units"

interface UnitDetailPanelProps {
  unit: RequirementUnit | null
  atoms: AtomicRequirement[]
  sources?: AtomSource[]
  onEdit: () => void
  onDelete: () => void
}

function Field({ label, value }: { label: string; value?: string | null }) {
  return (
    <div className="flex gap-2 text-sm">
      <span className="w-20 shrink-0 text-muted-foreground">{label}</span>
      <span className="min-w-0 flex-1 break-words">{value || "-"}</span>
    </div>
  )
}

export function UnitDetailPanel({
  unit,
  atoms,
  sources = [],
  onEdit,
  onDelete,
}: UnitDetailPanelProps) {
  if (!unit) {
    return (
      <Card className="flex h-full min-h-[420px] flex-col border-dashed">
        <CardContent className="flex flex-1 flex-col items-center justify-center gap-2 text-center">
          <MousePointerClick className="size-6 text-muted-foreground" />
          <p className="text-sm font-medium">选择一个需求单元</p>
          <p className="text-xs text-muted-foreground">
            点击左侧标题，详情与原子会固定显示在这里。
          </p>
        </CardContent>
      </Card>
    )
  }

  const spanByAtom = new Map(
    sources.map((source) => [source.atom_id, source.span_text]),
  )

  return (
    <Card className="flex h-full min-h-[420px] flex-col overflow-hidden">
      <CardHeader className="shrink-0 border-b">
        <CardTitle className="text-base">
          {unit.title || unit.external_id || "需求单元"}
        </CardTitle>
        <p className="text-xs text-muted-foreground">
          {requirementUnitNumber(unit)} · {requirementCategoryLabel(unit.category)}
        </p>
      </CardHeader>
      <CardContent className="min-h-0 flex-1 space-y-4 overflow-y-auto pt-4">
        <section className="space-y-1.5">
          <Field label="编号" value={requirementUnitNumber(unit)} />
          <Field label="章节" value={unit.section_no} />
          <Field label="章节标题" value={unit.section_title} />
          <Field label="分类" value={requirementCategoryLabel(unit.category)} />
          <Field label="域" value={unit.domain} />
          <Field label="容器" value={unit.is_container ? "是" : "否"} />
        </section>

        <section>
          <h3 className="text-sm font-medium">需求描述</h3>
          <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">
            {unit.description || unit.raw_text || "-"}
          </p>
        </section>

        <section>
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-medium">原子需求</h3>
            <span className="text-xs text-muted-foreground">
              {atoms.length} 条
            </span>
          </div>
          <div className="mt-2 space-y-2">
            {atoms.map((atom) => (
              <div
                key={atom.id ?? atom.text}
                className="rounded-md border px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                  <span className="rounded bg-muted px-1.5 py-0.5">
                    {atom.kind}
                  </span>
                  {atom.merge_method && (
                    <span className="rounded bg-muted px-1.5 py-0.5">
                      {atom.merge_method}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-sm">{atom.text}</p>
                {spanByAtom.get(atom.id ?? "") && (
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    来源：{spanByAtom.get(atom.id ?? "")}
                  </p>
                )}
              </div>
            ))}
            {atoms.length === 0 && (
              <p className="text-sm text-muted-foreground">暂无原子需求</p>
            )}
          </div>
        </section>
      </CardContent>
      <CardFooter className="shrink-0 gap-2 border-t">
        <Button type="button" variant="outline" size="sm" onClick={onEdit}>
          编辑单元
        </Button>
        <Button
          type="button"
          variant="destructive"
          size="sm"
          onClick={onDelete}
        >
          删除单元
        </Button>
      </CardFooter>
    </Card>
  )
}
