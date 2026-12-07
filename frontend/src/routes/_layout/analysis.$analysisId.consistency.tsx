import { createFileRoute, Link } from "@tanstack/react-router"
import { FileText, Play, RefreshCw, Square } from "lucide-react"
import { useState } from "react"

import type { Analysis } from "@/client/types.gen"
import { AuditView } from "@/components/Analysis/AuditView"
import { MappingView } from "@/components/Analysis/MappingView"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  useAnalysisPolling,
  useAtoms,
  useCancelRun,
  useElements,
  useMappings,
  useStartAnalysis,
  useUnits,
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

type ResultTab = "overview" | "mappings" | "audit"

const TABS: Array<[ResultTab, string]> = [
  ["overview", "概览"],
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

function MappingSummary({ analysisId }: { analysisId: string }) {
  const { data: units = [] } = useUnits(analysisId)
  const { data: atoms = [] } = useAtoms(analysisId)
  const { data: elements = [] } = useElements(analysisId)
  const { data: mappings = [] } = useMappings(analysisId)
  const mappedAtoms = new Set(mappings.map((mapping) => mapping.atom_id)).size

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {[
        ["需求单元", units.length],
        ["设计要素", elements.length],
        ["原子", atoms.length],
        ["已映射原子", mappedAtoms],
      ].map(([label, value]) => (
        <Card key={label}>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              {label}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-semibold">{value}</p>
            <p className="text-xs text-muted-foreground">
              {label === "已映射原子"
                ? `${mappings.length} 条映射关系`
                : "当前分析"}
            </p>
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

function ConsistencyPage() {
  const { analysisId } = Route.useParams()
  const { data: analysis } = useAnalysisPolling(analysisId)
  const { data: units = [] } = useUnits(analysisId)
  const { data: atoms = [] } = useAtoms(analysisId)
  const { data: elements = [] } = useElements(analysisId)
  const mappingsQuery = useMappings(analysisId)
  const startMutation = useStartAnalysis()
  const cancelMutation = useCancelRun()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [tab, setTab] = useState<ResultTab>("overview")

  if (!analysis) return null

  const status = analysis.status ?? "parsed"
  const dirty = Boolean(analysis.stats?.dirty)
  const documents = documentStats(analysis)
  const canStart =
    status !== "running" &&
    units.length > 0 &&
    atoms.length > 0 &&
    elements.length > 0
  // 启动时旧结果缓存已被丢弃：等本次运行的结果取回再渲染，避免闪回上一轮数据。
  const resultsLoading = mappingsQuery.isLoading
  const stopRequested = Boolean(analysis.stats?.cancel_requested)
  // 被停止后继续展示上一次的结果
  const showResults = status === "done" || status === "cancelled"
  const missingRequirements = units.length === 0 || atoms.length === 0
  const missingDesign = elements.length === 0
  const startLabel =
    status === "done"
      ? "重新生成映射"
      : status === "failed" || status === "cancelled"
        ? "重新运行"
        : "运行一致性分析"

  const stop = () => {
    if (!analysis.id) return
    cancelMutation.mutate(analysis.id, {
      onSuccess: () => showSuccessToast("已请求停止分析"),
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "停止失败"),
    })
  }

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
            需求或设计已修改，当前映射可能不再对应当前文档。请重新运行一致性分析。
          </AlertDescription>
        </Alert>
      )}

      {(missingRequirements || missingDesign) && (
        <Alert>
          <AlertTitle>请先完成结构解析</AlertTitle>
          <AlertDescription className="space-y-1">
            {missingRequirements && (
              <p>
                需求单元或原子为空，请先到
                <Link
                  to="/analysis/$analysisId/requirements"
                  params={{ analysisId }}
                  className="mx-1 underline"
                >
                  需求单元
                </Link>
                页面解析。
              </p>
            )}
            {missingDesign && (
              <p>
                设计要素为空，请先到
                <Link
                  to="/analysis/$analysisId/design"
                  params={{ analysisId }}
                  className="mx-1 underline"
                >
                  设计要素
                </Link>
                页面解析。
              </p>
            )}
            <p>一致性分析只使用已解析的数据，不会自动重新解析。</p>
          </AlertDescription>
        </Alert>
      )}

      <div className="flex flex-wrap items-center gap-3">
        {canStart && (
          <Button
            type="button"
            onClick={start}
            disabled={startMutation.isPending || status === "running"}
          >
            {startMutation.isPending ? (
              <RefreshCw className="size-4 animate-spin" />
            ) : (
              <Play className="size-4" />
            )}
            {status === "failed" ? "重新运行" : startLabel}
          </Button>
        )}
        {status === "running" && (
          <Button
            type="button"
            variant="destructive"
            onClick={stop}
            disabled={cancelMutation.isPending || stopRequested}
          >
            <Square className="size-4" />
            {cancelMutation.isPending || stopRequested
              ? "正在停止..."
              : "停止分析"}
          </Button>
        )}
        {status === "running" && (
          <p className="text-sm text-muted-foreground">
            分析运行中，页面会自动刷新。
          </p>
        )}
      </div>

      {!showResults && <DocumentCard documents={documents} />}

      {showResults && resultsLoading && (
        <p className="text-sm text-muted-foreground">
          正在加载本次运行的结果...
        </p>
      )}

      {showResults && !resultsLoading && (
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
                <MappingSummary analysisId={analysisId} />
                <DocumentCard documents={documents} />
              </div>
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
