import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { ArrowLeft, Sparkles } from "lucide-react"
import { useState } from "react"

import type { Analysis } from "@/client/types.gen"
import { AnalysisHistory } from "@/components/Analysis/AnalysisHistory"
import { ParseConfirm } from "@/components/Analysis/ParseConfirm"
import { UploadPanel } from "@/components/Analysis/UploadPanel"
import { Button } from "@/components/ui/button"
import { useStartAnalysis } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

export const Route = createFileRoute("/_layout/")({
  component: WorkspacePage,
  head: () => ({
    meta: [{ title: "一致性分析" }],
  }),
})

function WorkspacePage() {
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const startMutation = useStartAnalysis()
  const navigate = useNavigate()
  const { showErrorToast } = useCustomToast()

  const start = () => {
    if (!analysis?.id) return
    startMutation.mutate(analysis.id, {
      onSuccess: (started) => {
        navigate({
          to: "/analysis/$analysisId",
          params: { analysisId: started.id ?? analysis.id ?? "" },
        })
      },
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "启动失败"),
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
            上传两份文档，先确认解析统计，再运行规则与语义分析。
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
          onUpdated={setAnalysis}
          onStart={start}
        />
      ) : (
        <UploadPanel onCreated={setAnalysis} />
      )}

      {startMutation.isPending && (
        <p className="text-sm text-muted-foreground">正在启动分析...</p>
      )}

      <AnalysisHistory />
    </div>
  )
}
