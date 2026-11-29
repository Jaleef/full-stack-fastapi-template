import { useEffect, useState } from "react"

import type { Finding } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { useUpdateFinding } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

interface FindingSheetProps {
  finding: Finding | null
  open: boolean
  onOpenChange: (open: boolean) => void
}

const STATUS_OPTIONS = [
  { value: "open", label: "待处理" },
  { value: "confirmed", label: "已确认" },
  { value: "fixed", label: "已修复" },
  { value: "ignored", label: "已忽略" },
]

function refsText(refs?: string[] | null): string {
  return refs?.length ? refs.join("、") : "-"
}

export function FindingSheet({
  finding,
  open,
  onOpenChange,
}: FindingSheetProps) {
  const [note, setNote] = useState("")
  const updateMutation = useUpdateFinding()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  useEffect(() => {
    setNote(finding?.note ?? "")
  }, [finding])

  if (!finding) return null

  const update = (status: string, nextNote?: string) => {
    if (!finding.id) return
    updateMutation.mutate(
      {
        findingId: finding.id,
        status,
        note: nextNote ?? note,
      },
      {
        onSuccess: () => {
          showSuccessToast("问题状态已更新")
          onOpenChange(false)
        },
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "更新失败"),
      },
    )
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{finding.title}</SheetTitle>
          <SheetDescription>
            {finding.code} · {finding.severity} · {finding.dimension}
          </SheetDescription>
        </SheetHeader>

        <div className="space-y-4 px-4 pb-4">
          <section>
            <h3 className="text-sm font-medium">问题详情</h3>
            <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">
              {finding.detail || "-"}
            </p>
          </section>

          <section>
            <h3 className="text-sm font-medium">关联对象</h3>
            <dl className="mt-2 space-y-1 text-sm">
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-muted-foreground">
                  需求单元
                </dt>
                <dd className="break-all">{refsText(finding.unit_refs)}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-muted-foreground">
                  原子需求
                </dt>
                <dd className="break-all">{refsText(finding.atom_refs)}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="w-20 shrink-0 text-muted-foreground">
                  设计要素
                </dt>
                <dd className="break-all">{refsText(finding.element_refs)}</dd>
              </div>
            </dl>
          </section>

          <section>
            <h3 className="text-sm font-medium">证据</h3>
            {finding.evidence?.length ? (
              <div className="mt-2 space-y-2">
                {finding.evidence.map((item, index) => (
                  <pre
                    key={`${finding.id}-evidence-${index}`}
                    className="max-h-48 overflow-auto rounded-md bg-muted p-2 text-xs whitespace-pre-wrap"
                  >
                    {JSON.stringify(item, null, 2)}
                  </pre>
                ))}
              </div>
            ) : (
              <p className="mt-1 text-sm text-muted-foreground">暂无证据</p>
            )}
          </section>

          {finding.suggestion && (
            <section>
              <h3 className="text-sm font-medium">修改建议</h3>
              <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">
                {finding.suggestion}
              </p>
            </section>
          )}

          <section>
            <label htmlFor="finding-note" className="text-sm font-medium">
              复核备注
            </label>
            <textarea
              id="finding-note"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              rows={4}
              className="mt-2 w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px]"
              placeholder="填写确认依据、修复情况或忽略原因"
            />
          </section>
        </div>

        <SheetFooter>
          <div className="flex flex-wrap gap-2">
            {STATUS_OPTIONS.map((option) => (
              <Button
                key={option.value}
                type="button"
                size="sm"
                variant={
                  finding.status === option.value ? "default" : "outline"
                }
                disabled={updateMutation.isPending}
                onClick={() => update(option.value)}
              >
                {option.label}
              </Button>
            ))}
            <Button
              type="button"
              size="sm"
              disabled={updateMutation.isPending}
              onClick={() => update(finding.status ?? "open")}
            >
              保存备注
            </Button>
          </div>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
