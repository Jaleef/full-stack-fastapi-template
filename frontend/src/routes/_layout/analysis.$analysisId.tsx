import { createFileRoute, Link, Outlet } from "@tanstack/react-router"
import { ArrowLeft, Loader2 } from "lucide-react"

import { AnalysisProgress } from "@/components/Analysis/AnalysisProgress"
import { ExportMenu } from "@/components/Analysis/ExportMenu"
import {
  useAnalysisPolling,
  useAnalysisResultRefresh,
} from "@/hooks/useAnalysis"
import { useCurrentProject } from "@/hooks/useCurrentProject"

export const Route = createFileRoute("/_layout/analysis/$analysisId")({
  component: AnalysisLayout,
  head: () => ({
    meta: [{ title: "分析工作区" }],
  }),
})

const TABS = [
  {
    to: "/analysis/$analysisId/requirements",
    label: "需求单元",
  },
  {
    to: "/analysis/$analysisId/design",
    label: "设计要素",
  },
  {
    to: "/analysis/$analysisId/consistency",
    label: "一致性分析",
  },
] as const

const STATUS_LABELS: Record<string, string> = {
  parsed: "已解析",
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

function AnalysisLayout() {
  const { analysisId } = Route.useParams()
  // 记住当前项目，"返回工作台"就能回到项目工作台而不是全局页。
  const { projectId: currentProjectId } = useCurrentProject()
  const { data: analysis, isLoading, isError } = useAnalysisPolling(analysisId)
  // 运行结束后刷新数据，避免各子页面停留在上一次运行的结果上。
  useAnalysisResultRefresh(analysisId, analysis?.status)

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

  const status = analysis.status ?? "parsed"

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          {currentProjectId ? (
            <Link
              to="/projects/$projectId"
              params={{ projectId: currentProjectId }}
              className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              <ArrowLeft className="size-3.5" />
              返回项目工作台
            </Link>
          ) : (
            <Link
              to="/projects"
              className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              <ArrowLeft className="size-3.5" />
              返回项目管理
            </Link>
          )}
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">
            {analysis.title}
          </h1>
          <div className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
            <span
              className={`rounded-full px-2 py-0.5 font-medium ${
                STATUS_CLASSES[status] ?? "bg-muted text-muted-foreground"
              }`}
            >
              {STATUS_LABELS[status] ?? status}
            </span>
            <span>分析 ID：{analysis.id}</span>
          </div>
        </div>
        {status === "done" && analysis.id && (
          <ExportMenu analysisId={analysis.id} />
        )}
      </div>

      <AnalysisProgress analysis={analysis} />

      <nav className="flex flex-wrap gap-1 rounded-lg border bg-muted/30 p-1">
        {TABS.map((tab) => (
          <Link
            key={tab.to}
            to={tab.to}
            params={{ analysisId }}
            className="rounded-md px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
            activeProps={{
              className:
                "rounded-md bg-background px-3 py-1.5 text-sm font-medium text-foreground shadow-sm",
            }}
          >
            {tab.label}
          </Link>
        ))}
      </nav>

      <Outlet />
    </div>
  )
}
