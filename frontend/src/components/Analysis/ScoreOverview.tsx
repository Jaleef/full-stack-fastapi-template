import {
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  Gauge,
  Info,
} from "lucide-react"

import type { Analysis, Finding } from "@/client/types.gen"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"

interface ScoreOverviewProps {
  analysis: Analysis
  findings: Finding[]
}

const SEVERITY_ORDER: Record<string, number> = {
  blocker: 0,
  major: 1,
  minor: 2,
  info: 3,
}

const SEVERITY_LABELS: Record<string, string> = {
  blocker: "阻断",
  major: "主要",
  minor: "次要",
  info: "提示",
}

const SEVERITY_CLASSES: Record<string, string> = {
  blocker: "bg-destructive/15 text-destructive",
  major: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  minor: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  info: "bg-muted text-muted-foreground",
}

const DIMENSION_LABELS: Record<string, string> = {
  traceability: "可追溯性",
  completeness: "完整性",
  semantic: "语义一致性",
  interface_data: "接口与数据",
  performance: "性能",
  structural: "结构性",
  internal: "内部一致性",
}

function topFindings(findings: Finding[]): Finding[] {
  return [...findings]
    .sort((left, right) => {
      const severity =
        (SEVERITY_ORDER[left.severity ?? ""] ?? 9) -
        (SEVERITY_ORDER[right.severity ?? ""] ?? 9)
      if (severity !== 0) return severity
      return (left.code ?? "").localeCompare(right.code ?? "")
    })
    .slice(0, 10)
}

function metric(analysis: Analysis, key: string): number {
  const value = analysis.stats?.[key]
  return typeof value === "number" ? value : 0
}

export function ScoreOverview({ analysis, findings }: ScoreOverviewProps) {
  const counts = findings.reduce<Record<string, number>>((result, item) => {
    const severity = item.severity ?? "info"
    result[severity] = (result[severity] ?? 0) + 1
    return result
  }, {})

  const dimensionCounts = findings.reduce<Record<string, Finding[]>>(
    (result, item) => {
      const dimension = item.dimension ?? "internal"
      result[dimension] = [...(result[dimension] ?? []), item]
      return result
    },
    {},
  )

  const status = analysis.status ?? "parsed"
  let conclusion = "待运行"
  let ConclusionIcon = Gauge
  let conclusionClass = "text-muted-foreground"

  if (status === "running") {
    conclusion = "运行中"
  } else if (status === "failed") {
    conclusion = "运行失败"
    ConclusionIcon = AlertOctagon
    conclusionClass = "text-destructive"
  } else if (status === "done") {
    if ((counts.blocker ?? 0) > 0) {
      conclusion = "存在阻断问题"
      ConclusionIcon = AlertOctagon
      conclusionClass = "text-destructive"
    } else if ((counts.major ?? 0) > 0) {
      conclusion = "存在主要问题"
      ConclusionIcon = AlertTriangle
      conclusionClass = "text-amber-600 dark:text-amber-400"
    } else if (findings.length > 0) {
      conclusion = "仅有轻微问题"
      ConclusionIcon = Info
      conclusionClass = "text-sky-600 dark:text-sky-400"
    } else {
      conclusion = "未发现明显问题"
      ConclusionIcon = CheckCircle2
      conclusionClass = "text-emerald-600 dark:text-emerald-400"
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="flex flex-wrap items-center gap-4 pt-5">
          <div className={`rounded-full bg-muted p-3 ${conclusionClass}`}>
            <ConclusionIcon className="size-6" />
          </div>
          <div>
            <p className="text-xs text-muted-foreground">分析结论</p>
            <p className={`mt-0.5 text-xl font-semibold ${conclusionClass}`}>
              {conclusion}
            </p>
          </div>
          <div className="ml-auto grid grid-cols-2 gap-x-8 gap-y-1 text-sm sm:grid-cols-4">
            <div>
              <p className="text-xs text-muted-foreground">需求单元</p>
              <p className="font-semibold tabular-nums">
                {metric(analysis, "units")}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">设计要素</p>
              <p className="font-semibold tabular-nums">
                {metric(analysis, "elements")}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">问题</p>
              <p className="font-semibold tabular-nums">{findings.length}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Blockers</p>
              <p className="font-semibold tabular-nums">
                {counts.blocker ?? 0}
              </p>
            </div>
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">维度状态</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {Object.entries(dimensionCounts).length === 0 && (
              <p className="text-sm text-muted-foreground">暂无问题维度</p>
            )}
            {Object.entries(dimensionCounts).map(([dimension, items]) => {
              const blockers = items.filter(
                (item) => item.severity === "blocker",
              ).length
              const majors = items.filter(
                (item) => item.severity === "major",
              ).length
              return (
                <div
                  key={dimension}
                  className="flex items-center gap-3 rounded-md border px-3 py-2 text-sm"
                >
                  <span className="min-w-0 flex-1 truncate">
                    {DIMENSION_LABELS[dimension] ?? dimension}
                  </span>
                  {blockers > 0 && (
                    <span className="rounded bg-destructive/15 px-1.5 py-0.5 text-xs text-destructive">
                      {blockers} 阻断
                    </span>
                  )}
                  {majors > 0 && (
                    <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-xs text-amber-700 dark:text-amber-300">
                      {majors} 主要
                    </span>
                  )}
                  <span className="tabular-nums text-muted-foreground">
                    {items.length}
                  </span>
                </div>
              )
            })}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Top 10 问题</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {findings.length === 0 && (
              <p className="text-sm text-muted-foreground">暂无问题</p>
            )}
            {topFindings(findings).map((finding) => (
              <div
                key={finding.id ?? finding.code}
                className="flex items-start gap-2 rounded-md border px-3 py-2"
              >
                <span
                  className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium ${
                    SEVERITY_CLASSES[finding.severity ?? "info"] ??
                    SEVERITY_CLASSES.info
                  }`}
                >
                  {SEVERITY_LABELS[finding.severity ?? "info"] ??
                    finding.severity}
                </span>
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">
                    {finding.title}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {finding.code} · {finding.status}
                  </p>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
