import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react"

import type { Analysis } from "@/client/types.gen"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Card, CardContent } from "@/components/ui/card"

interface AnalysisProgressProps {
  analysis: Analysis
}

const STATUS_LABELS: Record<string, string> = {
  parsed: "已解析",
  running: "运行中",
  cancelled: "已取消",
  done: "已完成",
  failed: "失败",
}

const STAGE_LABELS: Record<string, string> = {
  queued: "排队",
  parsing: "解析文档结构",
  atoms: "拆分原子需求",
  clear: "清理旧结果",
  parse: "解析文档",
  units: "抽取需求单元",
  load_units: "加载需求单元",
  design: "抽取设计要素",
  load_design: "加载设计要素",
  semantic: "语义匹配",
  audit: "生成审计记录",
  rules: "执行确定性规则",
  aggregate: "汇总统计",
  reparsed: "已重解析",
  cancelling: "正在停止",
  cancelled: "已取消",
  done: "完成",
  failed: "失败",
}

const STATUS_CLASSES: Record<string, string> = {
  parsed: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  running: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  done: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  failed: "bg-destructive/15 text-destructive",
  cancelled: "bg-muted text-muted-foreground",
}

export function AnalysisProgress({ analysis }: AnalysisProgressProps) {
  const progress = Math.max(0, Math.min(100, analysis.progress ?? 0))
  const stage = STAGE_LABELS[analysis.stage ?? ""] ?? analysis.stage ?? "-"
  const status = analysis.status ?? "parsed"
  const running = status === "running"

  return (
    <Card>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
              STATUS_CLASSES[status] ?? "bg-muted text-muted-foreground"
            }`}
          >
            {running ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : status === "done" ? (
              <CheckCircle2 className="size-3.5" />
            ) : (
              <span className="size-1.5 rounded-full bg-current" />
            )}
            {STATUS_LABELS[status] ?? status}
          </span>
          <span className="text-sm text-muted-foreground">阶段：{stage}</span>
          <span className="ml-auto text-sm font-medium tabular-nums">
            {progress}%
          </span>
        </div>

        <div
          className="h-2 overflow-hidden rounded-full bg-muted"
          role="progressbar"
          aria-valuenow={progress}
          aria-valuemin={0}
          aria-valuemax={100}
        >
          <div
            className={`h-full rounded-full transition-all duration-500 ${
              status === "failed" ? "bg-destructive" : "bg-primary"
            }`}
            style={{ width: `${progress}%` }}
          />
        </div>

        {analysis.error && (
          <Alert variant={status === "cancelled" ? "default" : "destructive"}>
            <AlertTriangle className="size-4" />
            <AlertTitle>
              {status === "cancelled" ? "解析已取消" : "运行失败"}
            </AlertTitle>
            <AlertDescription>{analysis.error}</AlertDescription>
          </Alert>
        )}
      </CardContent>
    </Card>
  )
}
