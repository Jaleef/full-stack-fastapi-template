import { createFileRoute } from "@tanstack/react-router"
import { FileText, Play, RefreshCw } from "lucide-react"
import { useState } from "react"

import type { Analysis } from "@/client/types.gen"
import { AuditView } from "@/components/Analysis/AuditView"
import { FindingsTable } from "@/components/Analysis/FindingsTable"
import { MappingView } from "@/components/Analysis/MappingView"
import { ScoreOverview } from "@/components/Analysis/ScoreOverview"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  useAnalysisPolling,
  useFindings,
  useStartAnalysis,
} from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

export const Route = createFileRoute(
  "/_layout/analysis/$analysisId/consistency",
)({
  component: ConsistencyPage,
  head: () => ({
    meta: [{ title: "一致性分析" }],
  }),
})

type ResultTab = "overview" | "findings" | "mappings" | "audit"

const TABS: Array<[ResultTab, string]> = [
  ["overview", "概览"],
  ["findings", "问题"],
  ["mappings", "映射"],
  ["audit", "审计"],
]

interface DocumentStats {
  role: string
  filename: string
  blocks: number
  tables: number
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
      pages: Number(item.pages ?? 0),
    }))
}

function DocumentCard({ documents }: { documents: DocumentStats[] }) {
  return (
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
              {document.blocks} 块 / {document.tables} 表 / {document.pages} 页
            </span>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function ConsistencyPage() {
  const { analysisId } = Route.useParams()
  const { data: analysis } = useAnalysisPolling(analysisId)
  const { data: findings = [], isLoading: findingsLoading } =
    useFindings(analysisId)
  const startMutation = useStartAnalysis()
  const { showErrorToast } = useCustomToast()
  const [tab, setTab] = useState<ResultTab>("overview")

  if (!analysis) return null

  const status = analysis.status ?? "parsed"
  const dirty = Boolean(analysis.stats?.dirty)
  const documents = documentStats(analysis)
  const canStart = status === "parsed" || status === "failed"

  const start = () => {
    if (!analysis.id) return
    setTab("overview")
    startMutation.mutate(analysis.id, {
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "启动失败"),
    })
  }

  return (
    <div className="space-y-5">
      {dirty && (
        <Alert>
          <AlertTitle>结果已过期</AlertTitle>
          <AlertDescription>
            需求或设计已修改，当前问题与映射可能不再对应当前文档。请重新运行一致性分析。
          </AlertDescription>
        </Alert>
      )}

      <div className="flex flex-wrap items-center gap-3">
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
            {status === "failed" ? "重新运行" : "运行一致性分析"}
          </Button>
        )}
        {status === "running" && (
          <p className="text-sm text-muted-foreground">
            分析运行中，页面会自动刷新。
          </p>
        )}
      </div>

      {status !== "done" && <DocumentCard documents={documents} />}

      {status === "done" && (
        <>
          <nav className="flex flex-wrap gap-1 rounded-lg border bg-muted/30 p-1">
            {TABS.map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => setTab(value)}
                className={`rounded-md px-3 py-1.5 text-sm transition-colors ${
                  tab === value
                    ? "bg-background font-medium text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {label}
              </button>
            ))}
          </nav>

          <div className="space-y-4 xl:h-[calc(100vh-24rem)] xl:overflow-y-auto xl:pr-1">
            {tab === "overview" && (
              <div className="space-y-4">
                {findingsLoading ? (
                  <p className="text-sm text-muted-foreground">问题加载中...</p>
                ) : (
                  <ScoreOverview analysis={analysis} findings={findings} />
                )}
                <DocumentCard documents={documents} />
              </div>
            )}

            {tab === "findings" && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">问题清单</CardTitle>
                </CardHeader>
                <CardContent>
                  <FindingsTable analysisId={analysisId} />
                </CardContent>
              </Card>
            )}

            {tab === "mappings" && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">需求—设计映射</CardTitle>
                </CardHeader>
                <CardContent>
                  <MappingView analysisId={analysisId} />
                </CardContent>
              </Card>
            )}

            {tab === "audit" && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">解析审计</CardTitle>
                </CardHeader>
                <CardContent>
                  <AuditView analysisId={analysisId} />
                </CardContent>
              </Card>
            )}
          </div>
        </>
      )}
    </div>
  )
}
