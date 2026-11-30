import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { ArrowLeft, Sparkles } from "lucide-react"
import { useState } from "react"

import type { Analysis } from "@/client/types.gen"
import { AnalysisHistory } from "@/components/Analysis/AnalysisHistory"
import { ParseConfirm } from "@/components/Analysis/ParseConfirm"
import { UploadPanel } from "@/components/Analysis/UploadPanel"
import { Button } from "@/components/ui/button"
import { useParseAnalysis } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

export const Route = createFileRoute("/_layout/")({
  component: WorkspacePage,
  head: () => ({
    meta: [{ title: "一致性分析" }],
  }),
})

function WorkspacePage() {
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const parseMutation = useParseAnalysis()
  const navigate = useNavigate()
  const { showErrorToast, showSuccessToast } = useCustomToast()

  const parse = () => {
    if (!analysis?.id) return
    const analysisId = analysis.id
    parseMutation.mutate(analysisId, {
      onSuccess: (parsed) => {
        setAnalysis(parsed)
        showSuccessToast("结构解析完成，已进入需求单元")
        navigate({
          to: "/analysis/$analysisId/requirements",
          params: { analysisId },
        })
      },
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "解析失败"),
    })
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            <Sparkles className="size-3.5" />
            Requirements × Design
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">
            需求与设计一致性分析
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            上传两份文档，确认解析统计后进入需求/设计页，再运行一致性分析。
          </p>
        </div>
        {analysis && (
          <Button
            type="button"
            variant="ghost"
            onClick={() => setAnalysis(null)}
          >
            <ArrowLeft className="size-4" />
            重新选择文档
          </Button>
        )}
      </div>

      {analysis ? (
        <ParseConfirm
          analysis={analysis}
          parsePending={parseMutation.isPending}
          onUpdated={setAnalysis}
          onParse={parse}
          onOpenRequirements={() =>
            analysis.id &&
            navigate({
              to: "/analysis/$analysisId/requirements",
              params: { analysisId: analysis.id },
            })
          }
          onOpenConsistency={() =>
            analysis.id &&
            navigate({
              to: "/analysis/$analysisId/consistency",
              params: { analysisId: analysis.id },
            })
          }
        />
      ) : (
        <UploadPanel onCreated={setAnalysis} />
      )}

      {parseMutation.isPending && (
        <p className="text-sm text-muted-foreground">正在解析文档结构...</p>
      )}

      <AnalysisHistory />
    </div>
  )
}
