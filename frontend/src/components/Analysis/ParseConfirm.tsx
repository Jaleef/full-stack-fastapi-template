import {
  AlertTriangle,
  Database,
  FileText,
  RefreshCw,
} from "lucide-react"
import { useState } from "react"

import type { Analysis } from "@/client/types.gen"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { useUpdateAnalysisConfig } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

interface ParseConfirmProps {
  analysis: Analysis
  parsePending?: boolean
  onUpdated?: (analysis: Analysis) => void
  onParse?: () => void
  onOpenRequirements?: () => void
  onOpenConsistency?: () => void
}

interface DocumentStats {
  role: string
  filename: string
  blocks: number
  tables: number
  paragraphs: number
  images: number
  pages: number
  source: string
  page_start: number
  page_end: number
  warnings?: string[]
}

const SOURCE_OPTIONS = [
  { value: "all", label: "全部结构块" },
  { value: "tables", label: "仅表格" },
  { value: "paragraphs", label: "仅段落" },
  { value: "images", label: "仅图片" },
]

function readDocuments(analysis: Analysis): DocumentStats[] {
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
      images: Number(item.images ?? 0),
      pages: Number(item.pages ?? 0),
      source: String(item.source ?? "all"),
      page_start: Number(item.page_start ?? 1),
      page_end: Number(item.page_end ?? 0),
      warnings: Array.isArray(item.warnings) ? item.warnings.map(String) : [],
    }))
}

function readPageRange(
  analysis: Analysis,
  role: "requirements" | "design",
): { start: number; end: number } {
  const document = readDocuments(analysis).find((item) => item.role === role)
  return {
    start: document?.page_start ?? 1,
    end: document?.page_end ?? 0,
  }
}

function readSource(analysis: Analysis, role: string): string {
  const roleConfig = analysis.config?.[role]
  if (roleConfig && typeof roleConfig === "object") {
    const source = (roleConfig as Record<string, unknown>).source
    if (typeof source === "string") return source
  }
  return "all"
}

export function ParseConfirm({
  analysis,
  parsePending = false,
  onUpdated,
  onParse,
  onOpenRequirements,
  onOpenConsistency,
}: ParseConfirmProps) {
  const documents = readDocuments(analysis)
  const [sources, setSources] = useState<Record<string, string>>({
    requirements: readSource(analysis, "requirements"),
    design: readSource(analysis, "design"),
  })
  const [pageRanges, setPageRanges] = useState<
    Record<"requirements" | "design", { start: number; end: number }>
  >({
    requirements: readPageRange(analysis, "requirements"),
    design: readPageRange(analysis, "design"),
  })
  const updateMutation = useUpdateAnalysisConfig()
  const { showErrorToast } = useCustomToast()

  const totalBlocks = documents.reduce((sum, item) => sum + item.blocks, 0)
  const totalTables = documents.reduce((sum, item) => sum + item.tables, 0)
  const warnings = documents.flatMap((item) => item.warnings ?? [])

  const config = () => ({
    requirements: {
      source: sources.requirements,
      page_start: pageRanges.requirements.start,
      page_end: pageRanges.requirements.end,
    },
    design: {
      source: sources.design,
      page_start: pageRanges.design.start,
      page_end: pageRanges.design.end,
    },
  })

  const reconfigure = () => {
    updateMutation.mutate(
      {
        analysisId: analysis.id ?? "",
        config: config(),
      },
      {
        onSuccess: (updated) => {
          onUpdated?.(updated)
          setPageRanges({
            requirements: readPageRange(updated, "requirements"),
            design: readPageRange(updated, "design"),
          })
        },
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "重解析失败"),
      },
    )
  }

  const applyAndParse = async () => {
    if (!analysis.id) return
    try {
      const updated = await updateMutation.mutateAsync({
        analysisId: analysis.id,
        config: config(),
      })
      onUpdated?.(updated)
      onParse?.()
    } catch (error) {
      showErrorToast(error instanceof Error ? error.message : "保存页范围失败")
    }
  }

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>解析确认</CardTitle>
          <CardDescription>
            {analysis.title}：共 {totalBlocks} 个结构块、{totalTables} 张表。
            确认来源无误后解析文档，进入需求/设计页检查。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="grid gap-3 md:grid-cols-2">
            {documents.map((document) => (
              <div
                key={document.role}
                className="rounded-lg border bg-muted/30 p-4"
              >
                <div className="flex items-center gap-2">
                  <FileText className="size-4 text-muted-foreground" />
                  <span className="text-sm font-medium">
                    {document.role === "requirements" ? "需求文档" : "设计文档"}
                  </span>
                  <span className="ml-auto text-xs text-muted-foreground">
                    {document.filename}
                  </span>
                </div>
                <div className="mt-3 grid grid-cols-4 gap-2 text-center">
                  <div>
                    <p className="text-lg font-semibold">{document.blocks}</p>
                    <p className="text-[11px] text-muted-foreground">块</p>
                  </div>
                  <div>
                    <p className="text-lg font-semibold">{document.tables}</p>
                    <p className="text-[11px] text-muted-foreground">表</p>
                  </div>
                  <div>
                    <p className="text-lg font-semibold">
                      {document.paragraphs}
                    </p>
                    <p className="text-[11px] text-muted-foreground">段落</p>
                  </div>
                  <div>
                    <p className="text-lg font-semibold">{document.pages}</p>
                    <p className="text-[11px] text-muted-foreground">页</p>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {warnings.length > 0 && (
            <Alert variant="destructive">
              <AlertTriangle className="size-4" />
              <AlertTitle>解析告警</AlertTitle>
              <AlertDescription>
                {warnings.map((warning) => (
                  <p key={warning}>{warning}</p>
                ))}
              </AlertDescription>
            </Alert>
          )}

          <div className="grid gap-4 md:grid-cols-2">
            {(["requirements", "design"] as const).map((role) => (
              <div key={role} className="space-y-2">
                <label
                  htmlFor={`source-${role}`}
                  className="text-sm font-medium"
                >
                  {role === "requirements" ? "需求抽取来源" : "设计抽取来源"}
                </label>
                <select
                  id={`source-${role}`}
                  value={sources[role]}
                  onChange={(event) =>
                    setSources((current) => ({
                      ...current,
                      [role]: event.target.value,
                    }))
                  }
                  disabled={updateMutation.isPending}
                  className="h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px]"
                >
                  {SOURCE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <div className="grid grid-cols-2 gap-3">
                  <label
                    htmlFor={`page-start-${role}`}
                    className="space-y-1 text-sm"
                  >
                    <span className="font-medium">起始页</span>
                    <Input
                      id={`page-start-${role}`}
                      type="number"
                      min={1}
                      value={pageRanges[role].start}
                      onChange={(event) =>
                        setPageRanges((current) => ({
                          ...current,
                          [role]: {
                            ...current[role],
                            start: Number(event.target.value) || 1,
                          },
                        }))
                      }
                      disabled={updateMutation.isPending}
                    />
                  </label>
                  <label
                    htmlFor={`page-end-${role}`}
                    className="space-y-1 text-sm"
                  >
                    <span className="font-medium">结束页</span>
                    <Input
                      id={`page-end-${role}`}
                      type="number"
                      min={0}
                      value={pageRanges[role].end}
                      onChange={(event) =>
                        setPageRanges((current) => ({
                          ...current,
                          [role]: {
                            ...current[role],
                            end: Number(event.target.value) || 0,
                          },
                        }))
                      }
                      disabled={updateMutation.isPending}
                    />
                  </label>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  结束页 0 表示不限制；默认值来自环境变量。
                </p>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              variant="outline"
              onClick={reconfigure}
              disabled={updateMutation.isPending}
            >
              <RefreshCw className="size-4" />
              {updateMutation.isPending
                ? "重解析中..."
                : "应用来源与页范围"}
            </Button>
            <Button
              type="button"
              onClick={applyAndParse}
              disabled={
                parsePending ||
                updateMutation.isPending ||
                !analysis.id
              }
            >
              <RefreshCw
                className={`size-4 ${
                  parsePending || updateMutation.isPending
                    ? "animate-spin"
                    : ""
                }`}
              />
              {parsePending || updateMutation.isPending
                ? "解析中..."
                : "解析文档并进入需求页"}
            </Button>
            {Boolean(analysis.stats?.structure_parsed) &&
              onOpenRequirements && (
                <Button
                  type="button"
                  variant="outline"
                  onClick={onOpenRequirements}
                >
                  查看已有需求单元
                </Button>
              )}
            {Boolean(analysis.stats?.structure_parsed) && onOpenConsistency && (
              <Button
                type="button"
                variant="outline"
                onClick={onOpenConsistency}
              >
                一致性分析
              </Button>
            )}
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <Database className="size-3.5" />
              重解析只改变切块来源，不会重新上传文件
            </p>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
