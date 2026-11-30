import { Link } from "@tanstack/react-router"
import { ChevronRight, Clock3, Loader2 } from "lucide-react"

import type { Analysis } from "@/client/types.gen"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { useAnalyses } from "@/hooks/useAnalysis"

const STATUS_LABELS: Record<string, string> = {
  parsed: "待运行",
  running: "运行中",
  cancelled: "已取消",
  done: "已完成",
  failed: "失败",
}

const STATUS_CLASSES: Record<string, string> = {
  parsed: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  running: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  cancelled: "bg-muted text-muted-foreground",
  done: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  failed: "bg-destructive/15 text-destructive",
}

function formatTime(value?: string | null): string {
  if (!value) return "-"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return "-"
  return date.toLocaleString("zh-CN", { hour12: false })
}

function numberStat(analysis: Analysis, key: string): number {
  const value = analysis.stats?.[key]
  return typeof value === "number" ? value : 0
}

function AnalysisRow({ analysis }: { analysis: Analysis }) {
  const status = analysis.status ?? "parsed"
  const progress = Math.max(0, Math.min(100, analysis.progress ?? 0))
  const findings = numberStat(analysis, "findings")
  const units = numberStat(analysis, "units")

  return (
    <Link
      to="/analysis/$analysisId"
      params={{ analysisId: analysis.id ?? "" }}
      className="block rounded-lg border p-4 transition-colors hover:bg-accent/50"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium ${
            STATUS_CLASSES[status] ?? "bg-muted text-muted-foreground"
          }`}
        >
          {status === "running" && <Loader2 className="size-3 animate-spin" />}
          {STATUS_LABELS[status] ?? status}
        </span>
        <span className="min-w-0 truncate text-sm font-medium">
          {analysis.title}
        </span>
        <ChevronRight className="ml-auto size-4 text-muted-foreground" />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="flex items-center gap-1">
          <Clock3 className="size-3.5" />
          {formatTime(analysis.created_at)}
        </span>
        <span>需求单元 {units}</span>
        <span>问题 {findings}</span>
        {status === "running" && <span>{progress}%</span>}
      </div>
      {status === "running" && (
        <div className="mt-2 h-1 overflow-hidden rounded-full bg-muted">
          <div
            className="h-full rounded-full bg-primary transition-all"
            style={{ width: `${progress}%` }}
          />
        </div>
      )}
    </Link>
  )
}

export function AnalysisHistory() {
  const { data, isLoading, isError } = useAnalyses()

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">最近分析</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {isLoading && (
          <p className="text-sm text-muted-foreground">加载中...</p>
        )}
        {isError && (
          <p className="text-sm text-destructive">历史记录加载失败</p>
        )}
        {!isLoading && !isError && (data?.length ?? 0) === 0 && (
          <p className="text-sm text-muted-foreground">
            还没有分析记录，先上传两份文档。
          </p>
        )}
        {data?.map((analysis) => (
          <AnalysisRow
            key={analysis.id ?? analysis.title}
            analysis={analysis}
          />
        ))}
      </CardContent>
    </Card>
  )
}
