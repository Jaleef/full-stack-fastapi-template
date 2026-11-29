import { createFileRoute, Link } from "@tanstack/react-router"
import { ArrowLeft, FileText, Loader2, Play, RefreshCw } from "lucide-react"

import type { Analysis } from "@/client/types.gen"
import { AnalysisProgress } from "@/components/Analysis/AnalysisProgress"
import { AuditView } from "@/components/Analysis/AuditView"
import { ExportMenu } from "@/components/Analysis/ExportMenu"
import { FindingsTable } from "@/components/Analysis/FindingsTable"
import { MappingView } from "@/components/Analysis/MappingView"
import { ScoreOverview } from "@/components/Analysis/ScoreOverview"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  useAnalysisPolling,
  useFindings,
  useStartAnalysis,
} from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

export const Route = createFileRoute("/_layout/analysis/$analysisId")({
  component: AnalysisPage,
  head: () => ({
    meta: [{ title: "分析结果" }],
  }),
})

interface DocumentStats {
  role: string
  filename: string
  blocks: number
  tables: number
  paragraphs: number
  pages: number
}

function documentStats(analysis: Analysis): DocumentStats[] {
  const value = analysis.stats?.documents
  if (!Array.isArray(value)) return []
  return value
    .filter((item): item is Record<string, unknown> => Boolean(item))
    .map((item) => ({
      role: String(item.role ?? ""),
      filename: String(item.filename ?? ""),
      blocks: Number(item.blocks ?? 0),
      tables: Number(item.tables ?? 0),
      paragraphs: Number(item.paragraphs ?? 0),
      pages: Number(item.pages ?? 0),
    }))
}

function AnalysisPage() {
  const { analysisId } = Route.useParams()
  const { data: analysis, isLoading, isError } = useAnalysisPolling(analysisId)
  const { data: findings = [], isLoading: findingsLoading } =
    useFindings(analysisId)
  const startMutation = useStartAnalysis()
  const { showErrorToast } = useCustomToast()

  if (isLoading) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" />
        加载分析...
      </p>
    )
  }

  if (isError || !analysis) {
    return <p className="text-sm text-destructive">分析加载失败</p>
  }

  const documents = documentStats(analysis)
  const canStart = analysis.status === "parsed" || analysis.status === "failed"

  const start = () => {
    if (!analysis.id) return
    startMutation.mutate(analysis.id, {
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "启动失败"),
    })
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link
            to="/"
            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="size-3.5" />
            返回工作台
          </Link>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">
            {analysis.title}
          </h1>
          <p className="mt-1 text-xs text-muted-foreground">
            分析 ID：{analysis.id}
          </p>
        </div>
        {canStart && (
          <Button
            type="button"
            onClick={start}
            disabled={startMutation.isPending}
          >
            {startMutation.isPending ? (
              <RefreshCw className="size-4 animate-spin" />
            ) : (
              <Play className="size-4" />
            )}
            {analysis.status === "failed" ? "重新运行" : "开始分析"}
          </Button>
        )}
        {analysis.status === "done" && analysis.id && (
          <ExportMenu analysisId={analysis.id} />
        )}
      </div>

      <AnalysisProgress analysis={analysis} />

      {analysis.status === "done" &&
        (findingsLoading ? (
          <p className="text-sm text-muted-foreground">问题加载中...</p>
        ) : (
          <ScoreOverview analysis={analysis} findings={findings} />
        ))}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">问题清单</CardTitle>
        </CardHeader>
        <CardContent>
          <FindingsTable analysisId={analysisId} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">需求—设计映射</CardTitle>
        </CardHeader>
        <CardContent>
          <MappingView analysisId={analysisId} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">解析审计</CardTitle>
        </CardHeader>
        <CardContent>
          <AuditView analysisId={analysisId} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">解析文档</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {documents.length === 0 && (
            <p className="text-sm text-muted-foreground">暂无文档统计</p>
          )}
          {documents.map((document) => (
            <div
              key={document.role}
              className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border px-3 py-2 text-sm"
            >
              <FileText className="size-4 text-muted-foreground" />
              <span className="font-medium">
                {document.role === "requirements" ? "需求文档" : "设计文档"}
              </span>
              <span className="min-w-0 truncate text-xs text-muted-foreground">
                {document.filename}
              </span>
              <span className="ml-auto text-xs text-muted-foreground">
                {document.blocks} 块 / {document.tables} 表 / {document.pages}{" "}
                页
              </span>
            </div>
          ))}
        </CardContent>
      </Card>

      {analysis.status === "running" && (
        <p className="text-xs text-muted-foreground">
          运行中会自动刷新（1.5 秒）。
        </p>
      )}
    </div>
  )
}
