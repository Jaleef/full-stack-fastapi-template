import { Plus, RefreshCw, Search } from "lucide-react"
import { useMemo, useState } from "react"

import type { AtomicRequirement, RequirementUnit } from "@/client/types.gen"
import { UnitDeleteDialog } from "@/components/Requirements/UnitDeleteDialog"
import { UnitDetailPanel } from "@/components/Requirements/UnitDetailPanel"
import { UnitFormDialog } from "@/components/Requirements/UnitFormDialog"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import {
  useAnalysis,
  useAtomSources,
  useAtoms,
  useParseAnalysis,
  useUnits,
} from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"
import { requirementUnitNumber } from "@/lib/units"

interface RequirementsPageProps {
  analysisId: string
}

const CATEGORY_LABELS: Record<string, string> = {
  functional: "功能",
  performance: "性能",
  interface: "接口",
  data: "数据",
  security: "安全",
  ui: "界面",
  constraint: "约束",
  other: "其他",
  clause: "条款",
}

export function RequirementsPage({ analysisId }: RequirementsPageProps) {
  const { data: units = [], isLoading, isError } = useUnits(analysisId)
  const { data: atoms = [] } = useAtoms(analysisId)
  const { data: sources = [] } = useAtomSources(analysisId)
  const { data: analysis } = useAnalysis(analysisId)
  const parseMutation = useParseAnalysis()
  const { showErrorToast, showSuccessToast } = useCustomToast()

  const [query, setQuery] = useState("")
  const [category, setCategory] = useState("all")
  const [domain, setDomain] = useState("all")
  const [selected, setSelected] = useState<RequirementUnit | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<RequirementUnit | null>(null)
  const [deleteOpen, setDeleteOpen] = useState(false)

  const atomsById = useMemo(
    () =>
      new Map((atoms as AtomicRequirement[]).map((atom) => [atom.id, atom])),
    [atoms],
  )
  const atomsByUnit = useMemo(() => {
    const result = new Map<string, AtomicRequirement[]>()
    for (const source of sources) {
      const atom = atomsById.get(source.atom_id)
      if (!atom) continue
      result.set(source.unit_id, [...(result.get(source.unit_id) ?? []), atom])
    }
    return result
  }, [sources, atomsById])

  const categories = useMemo(
    () =>
      Array.from(
        new Set(
          (units as RequirementUnit[])
            .map((unit) => unit.category)
            .filter((value): value is string => Boolean(value)),
        ),
      ).sort(),
    [units],
  )
  const domains = useMemo(
    () =>
      Array.from(
        new Set(
          (units as RequirementUnit[])
            .map((unit) => unit.domain)
            .filter((value): value is string => Boolean(value)),
        ),
      ).sort(),
    [units],
  )

  const filtered = useMemo(() => {
    const text = query.trim().toLowerCase()
    return (units as RequirementUnit[]).filter((unit) => {
      if (category !== "all" && unit.category !== category) return false
      if (domain !== "all" && unit.domain !== domain) return false
      if (!text) return true
      return [unit.title, unit.unit_key, unit.description]
        .filter(Boolean)
        .some((value) => value?.toLowerCase().includes(text))
    })
  }, [units, query, category, domain])

  const structureParsed = Boolean(analysis?.stats?.structure_parsed)
  const needsSectionRefresh =
    structureParsed &&
    (units as RequirementUnit[]).some(
      (unit) => !unit.section_no || !unit.domain,
    )

  const parse = () => {
    if (
      structureParsed &&
      !window.confirm(
        "重新解析会清空当前需求单元、原子和设计要素，并重建解析结果。确定继续吗？",
      )
    ) {
      return
    }
    parseMutation.mutate(analysisId, {
      onSuccess: () => showSuccessToast("结构解析完成"),
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "解析失败"),
    })
  }

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  return (
    <div className="grid gap-4 xl:h-[calc(100vh-15rem)] xl:grid-cols-[minmax(0,1fr)_380px]">
      <Card className="flex min-h-0 min-w-0 flex-col overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <div>
            <CardTitle className="text-base">需求单元</CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              共 {units.length} 条，当前显示 {filtered.length} 条
            </p>
          </div>
          <div className="flex gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={parse}
              disabled={parseMutation.isPending}
            >
              <RefreshCw
                className={`size-4 ${
                  parseMutation.isPending ? "animate-spin" : ""
                }`}
              />
              {parseMutation.isPending
                ? "解析中..."
                : structureParsed
                  ? "重新解析"
                  : "解析文档"}
            </Button>
            <Button type="button" onClick={openCreate}>
              <Plus className="size-4" />
              新建单元
            </Button>
          </div>
        </CardHeader>
        <CardContent className="min-h-0 flex-1 space-y-3 overflow-y-auto">
          {needsSectionRefresh && (
            <Alert>
              <AlertDescription>
                当前是旧解析结果，部分单元缺少章节/域。点击右上角“重新解析”刷新编号、章节与域。
              </AlertDescription>
            </Alert>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-56 flex-1">
              <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索编号、标题、描述"
                className="pl-8"
              />
            </div>
            <select
              value={category}
              onChange={(event) => setCategory(event.target.value)}
              aria-label="分类过滤"
              className="h-9 rounded-md border border-input bg-transparent px-2 text-sm"
            >
              <option value="all">全部分类</option>
              {categories.map((item) => (
                <option key={item} value={item}>
                  {CATEGORY_LABELS[item] ?? item}
                </option>
              ))}
            </select>
            <select
              value={domain}
              onChange={(event) => setDomain(event.target.value)}
              aria-label="域过滤"
              className="h-9 rounded-md border border-input bg-transparent px-2 text-sm"
            >
              <option value="all">全部域</option>
              {domains.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </div>

          {isLoading && (
            <p className="text-sm text-muted-foreground">加载需求单元...</p>
          )}
          {isError && (
            <p className="text-sm text-destructive">需求单元加载失败</p>
          )}

          {!isLoading && !isError && (
            <div className="overflow-hidden rounded-lg border">
              <table className="w-full text-sm">
                <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="w-28 whitespace-nowrap px-3 py-2 font-medium">
                      编号
                    </th>
                    <th className="px-3 py-2 font-medium">标题</th>
                    <th className="px-3 py-2 font-medium">分类</th>
                    <th className="px-3 py-2 font-medium">域</th>
                    <th className="px-3 py-2 font-medium">章节</th>
                    <th className="px-3 py-2 font-medium">原子</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((unit) => (
                    <tr
                      key={unit.id ?? unit.unit_key}
                      className="border-t hover:bg-muted/30"
                    >
                      <td className="w-28 whitespace-nowrap px-3 py-2 align-top text-xs text-muted-foreground">
                        {requirementUnitNumber(unit)}
                      </td>
                      <td className="px-3 py-2 align-top">
                        <button
                          type="button"
                          className="text-left font-medium hover:underline"
                          onClick={() => setSelected(unit)}
                        >
                          {unit.title || unit.description?.slice(0, 40) || "-"}
                        </button>
                        <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
                          {unit.description || ""}
                        </p>
                      </td>
                      <td className="px-3 py-2 align-top text-xs">
                        {CATEGORY_LABELS[unit.category ?? ""] ??
                          unit.category ??
                          "-"}
                      </td>
                      <td className="px-3 py-2 align-top text-xs">
                        {unit.domain || "-"}
                      </td>
                      <td className="px-3 py-2 align-top text-xs text-muted-foreground">
                        <div>{unit.section_no || "-"}</div>
                        {unit.section_title && (
                          <div className="mt-0.5 line-clamp-1 text-[11px]">
                            {unit.section_title}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2 align-top text-xs">
                        {atomsByUnit.get(unit.id ?? "")?.length ?? 0}
                      </td>
                    </tr>
                  ))}
                  {filtered.length === 0 && (
                    <tr>
                      <td
                        colSpan={6}
                        className="px-3 py-8 text-center text-sm text-muted-foreground"
                      >
                        {structureParsed
                          ? "没有符合条件的单元"
                          : "文档尚未解析，请先解析文档"}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <UnitDetailPanel
        unit={selected}
        atoms={selected ? (atomsByUnit.get(selected.id ?? "") ?? []) : []}
        sources={
          selected
            ? sources.filter((source) => source.unit_id === selected.id)
            : []
        }
        onEdit={() => {
          if (!selected) return
          setEditing(selected)
          setFormOpen(true)
        }}
        onDelete={() => setDeleteOpen(true)}
      />

      <UnitFormDialog
        analysisId={analysisId}
        open={formOpen}
        unit={editing}
        onOpenChange={(open) => {
          setFormOpen(open)
          if (!open) setEditing(null)
        }}
        onSaved={() => {
          setSelected(null)
        }}
      />

      <UnitDeleteDialog
        analysisId={analysisId}
        unit={selected}
        open={deleteOpen}
        onOpenChange={(open) => {
          setDeleteOpen(open)
          if (!open) setSelected(null)
        }}
        onDeleted={() => setSelected(null)}
      />
    </div>
  )
}
