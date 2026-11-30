import { Loader2 } from "lucide-react"

import type { AtomicRequirement, RequirementUnit } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import type { AtomSource } from "@/hooks/useAnalysis"

interface UnitSheetProps {
  unit: RequirementUnit | null
  atoms: AtomicRequirement[]
  sources?: AtomSource[]
  open: boolean
  onOpenChange: (open: boolean) => void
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

export function UnitSheet({
  unit,
  atoms,
  sources = [],
  open,
  onOpenChange,
  onEdit,
  onDelete,
}: UnitSheetProps) {
  if (!unit) return null

  const spanByAtom = new Map(
    sources.map((source) => [source.atom_id, source.span_text]),
  )

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>
            {unit.title || unit.external_id || "需求单元"}
          </SheetTitle>
          <SheetDescription>
            {unit.external_id || unit.unit_key} · {unit.category || "other"}
          </SheetDescription>
        </SheetHeader>

        <div className="space-y-4 px-4 pb-4">
          <section className="space-y-1.5">
            <Field label="编号" value={unit.external_id} />
            <Field label="父需求" value={unit.parent_external_id} />
            <Field label="章节" value={unit.section_no} />
            <Field label="章节标题" value={unit.section_title} />
            <Field label="分类" value={unit.category} />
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
            {atoms.length === 0 && (
              <p className="mt-2 flex items-center gap-1 text-sm text-muted-foreground">
                <Loader2 className="size-3.5" />
                暂无原子，运行解析或一致性分析后生成。
              </p>
            )}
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
            </div>
          </section>
        </div>

        <SheetFooter>
          <div className="flex gap-2">
            <Button type="button" variant="outline" onClick={onEdit}>
              编辑单元
            </Button>
            <Button type="button" variant="destructive" onClick={onDelete}>
              删除单元
            </Button>
          </div>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
