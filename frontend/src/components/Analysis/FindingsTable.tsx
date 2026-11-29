import { Filter, Search } from "lucide-react"
import { useMemo, useState } from "react"

import type { Finding } from "@/client/types.gen"
import { FindingSheet } from "@/components/Analysis/FindingSheet"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useFindings } from "@/hooks/useAnalysis"

interface FindingsTableProps {
  analysisId: string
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

const STATUS_LABELS: Record<string, string> = {
  open: "待处理",
  confirmed: "已确认",
  fixed: "已修复",
  ignored: "已忽略",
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

function FilterSelect({
  value,
  onChange,
  options,
  label,
}: {
  value: string
  onChange: (value: string) => void
  options: { value: string; label: string }[]
  label: string
}) {
  return (
    <label className="flex items-center gap-2 text-xs text-muted-foreground">
      <Filter className="size-3.5" />
      <select
        aria-label={label}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-8 rounded-md border border-input bg-transparent px-2 text-xs shadow-xs outline-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px]"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  )
}

export function FindingsTable({ analysisId }: FindingsTableProps) {
  const { data: findings = [], isLoading, isError } = useFindings(analysisId)
  const [severity, setSeverity] = useState("all")
  const [dimension, setDimension] = useState("all")
  const [status, setStatus] = useState("all")
  const [query, setQuery] = useState("")
  const [selected, setSelected] = useState<Finding | null>(null)

  const dimensions = useMemo(
    () => Array.from(new Set(findings.map((item) => item.dimension))).sort(),
    [findings],
  )

  const filtered = useMemo(() => {
    const text = query.trim().toLowerCase()
    return findings.filter((item) => {
      if (severity !== "all" && item.severity !== severity) return false
      if (dimension !== "all" && item.dimension !== dimension) return false
      if (status !== "all" && item.status !== status) return false
      if (!text) return true
      return [item.title, item.code, item.detail]
        .filter(Boolean)
        .some((value) => value?.toLowerCase().includes(text))
    })
  }, [findings, severity, dimension, status, query])

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-56 flex-1">
          <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索标题、编码或详情"
            className="pl-8"
          />
        </div>
        <FilterSelect
          label="严重度"
          value={severity}
          onChange={setSeverity}
          options={[
            { value: "all", label: "全部严重度" },
            { value: "blocker", label: "阻断" },
            { value: "major", label: "主要" },
            { value: "minor", label: "次要" },
            { value: "info", label: "提示" },
          ]}
        />
        <FilterSelect
          label="维度"
          value={dimension}
          onChange={setDimension}
          options={[
            { value: "all", label: "全部维度" },
            ...dimensions.map((item) => ({
              value: item,
              label: DIMENSION_LABELS[item] ?? item,
            })),
          ]}
        />
        <FilterSelect
          label="状态"
          value={status}
          onChange={setStatus}
          options={[
            { value: "all", label: "全部状态" },
            ...Object.entries(STATUS_LABELS).map(([value, label]) => ({
              value,
              label,
            })),
          ]}
        />
        <span className="text-xs text-muted-foreground">
          {filtered.length} / {findings.length}
        </span>
      </div>

      {isLoading && (
        <p className="text-sm text-muted-foreground">加载问题中...</p>
      )}
      {isError && <p className="text-sm text-destructive">问题加载失败</p>}

      {!isLoading && !isError && (
        <div className="overflow-hidden rounded-lg border">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">严重度</th>
                <th className="px-3 py-2 font-medium">问题</th>
                <th className="px-3 py-2 font-medium">维度</th>
                <th className="px-3 py-2 font-medium">状态</th>
                <th className="px-3 py-2 font-medium">操作</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((finding) => (
                <tr
                  key={finding.id ?? finding.code}
                  className="border-t hover:bg-muted/30"
                >
                  <td className="px-3 py-2 align-top">
                    <span
                      className={`inline-block rounded px-1.5 py-0.5 text-[11px] font-medium ${
                        SEVERITY_CLASSES[finding.severity] ??
                        SEVERITY_CLASSES.info
                      }`}
                    >
                      {SEVERITY_LABELS[finding.severity] ?? finding.severity}
                    </span>
                  </td>
                  <td className="max-w-xl px-3 py-2 align-top">
                    <p className="font-medium">{finding.title}</p>
                    <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">
                      {finding.code} · {finding.detail || "无详情"}
                    </p>
                  </td>
                  <td className="px-3 py-2 align-top text-xs text-muted-foreground">
                    {DIMENSION_LABELS[finding.dimension] ?? finding.dimension}
                  </td>
                  <td className="px-3 py-2 align-top text-xs text-muted-foreground">
                    {STATUS_LABELS[finding.status ?? "open"] ?? finding.status}
                  </td>
                  <td className="px-3 py-2 align-top">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => setSelected(finding)}
                    >
                      查看
                    </Button>
                  </td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <tr>
                  <td
                    colSpan={5}
                    className="px-3 py-6 text-center text-sm text-muted-foreground"
                  >
                    没有符合条件的问题
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      <FindingSheet
        finding={selected}
        open={Boolean(selected)}
        onOpenChange={(open) => {
          if (!open) setSelected(null)
        }}
      />
    </div>
  )
}
