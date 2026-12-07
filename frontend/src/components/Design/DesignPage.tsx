import { Plus, RefreshCw, Search, Square } from "lucide-react"
import { Fragment, useEffect, useMemo, useRef, useState } from "react"

import type { DesignElement } from "@/client/types.gen"
import { ElementDeleteDialog } from "@/components/Design/ElementDeleteDialog"
import { ElementDetailPanel } from "@/components/Design/ElementDetailPanel"
import { ElementFormDialog } from "@/components/Design/ElementFormDialog"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import {
  isParsing,
  useAnalysis,
  useCancelAnalysis,
  useElements,
  useParseDesign,
} from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"
import { designElementNumber } from "@/lib/units"

interface DesignPageProps {
  analysisId: string
}

const KIND_LABELS: Record<string, string> = {
  module: "模块",
  submodule: "子模块",
  interface: "接口",
  data_table: "数据表",
  page: "页面",
  algorithm: "算法",
  constraint: "约束",
  nfr: "非功能",
}

export function DesignPage({ analysisId }: DesignPageProps) {
  const { data: analysis } = useAnalysis(analysisId)
  // parsing：正在结构解析；busy：任何运行中（含一致性分析）
  const parsing = isParsing(analysis)
  const busy = analysis?.status === "running"
  const { data: elements = [], isLoading, isError } = useElements(
    analysisId,
    parsing ? 1500 : false,
  )
  const parseMutation = useParseDesign()
  const cancelMutation = useCancelAnalysis()
  const { showErrorToast, showSuccessToast } = useCustomToast()

  // 解析结束（完成 / 被停止 / 失败）时提示；接口已后台化，不能再靠 mutate 的 onSuccess
  const wasParsing = useRef(false)
  useEffect(() => {
    if (parsing) {
      wasParsing.current = true
      return
    }
    if (!wasParsing.current) return
    wasParsing.current = false
    if (analysis?.status === "cancelled") {
      showSuccessToast("解析已停止，已恢复上一次的结果")
    } else if (analysis?.status === "failed") {
      showErrorToast(analysis.error || "解析失败")
    } else if (analysis?.status === "parsed") {
      showSuccessToast("结构解析完成")
    }
  }, [
    parsing,
    analysis?.status,
    analysis?.error,
    showSuccessToast,
    showErrorToast,
  ])

  const [query, setQuery] = useState("")
  const [kind, setKind] = useState("all")
  const [domain, setDomain] = useState("all")
  const [selected, setSelected] = useState<DesignElement | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<DesignElement | null>(null)
  const [deleteOpen, setDeleteOpen] = useState(false)

  const numberById = useMemo(
    () =>
      new Map(
        (elements as DesignElement[]).map((element, index) => [
          element.id ?? element.element_key,
          designElementNumber(index),
        ]),
      ),
    [elements],
  )

  const kinds = useMemo(
    () =>
      Array.from(
        new Set((elements as DesignElement[]).map((item) => item.kind)),
      )
        .filter(Boolean)
        .sort(),
    [elements],
  )
  const domains = useMemo(
    () =>
      Array.from(
        new Set(
          (elements as DesignElement[])
            .map((item) => item.domain)
            .filter((value): value is string => Boolean(value)),
        ),
      ).sort(),
    [elements],
  )

  const filtered = useMemo(() => {
    const text = query.trim().toLowerCase()
    return (elements as DesignElement[]).filter((element) => {
      if (kind !== "all" && element.kind !== kind) return false
      if (domain !== "all" && element.domain !== domain) return false
      if (!text) return true
      return [
        element.name,
        element.code,
        element.description,
        element.element_key,
      ]
        .filter(Boolean)
        .some((value) => value?.toLowerCase().includes(text))
    })
  }, [elements, query, kind, domain])

  const grouped = useMemo(() => {
    const modules = filtered.filter((item) => item.kind === "module")
    const submodules = filtered.filter((item) => item.kind === "submodule")
    const children = new Map<string, DesignElement[]>()
    const attached = new Set<string>()
    for (const child of submodules) {
      if (!child.parent_code) continue
      children.set(child.parent_code, [
        ...(children.get(child.parent_code) ?? []),
        child,
      ])
      attached.add(child.id ?? "")
    }
    const orphans = submodules.filter((item) => !attached.has(item.id ?? ""))
    const others = filtered.filter(
      (item) => item.kind !== "module" && item.kind !== "submodule",
    )
    return { modules, children, orphans, others }
  }, [filtered])

  const structureParsed = Boolean(
    analysis?.stats?.design_parsed ?? analysis?.stats?.structure_parsed,
  )

  const parse = () => {
    if (
      structureParsed &&
      !window.confirm(
        "重新解析设计要素会清空当前设计要素、映射和问题，但不会重建需求单元与原子。确定继续吗？",
      )
    ) {
      return
    }
    parseMutation.mutate(analysisId, {
      // 解析已改为后台执行：这里只代表"已开始"，结束提示由 parsing 状态变化触发
      onSuccess: () => showSuccessToast("解析已开始"),
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "解析失败"),
    })
  }

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  const cancel = () => {
    cancelMutation.mutate(analysisId, {
      onSuccess: () => showSuccessToast("已请求停止解析"),
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "停止失败"),
    })
  }

  const row = (element: DesignElement, indent = false) => (
    <tr
      key={element.id ?? element.element_key}
      className="border-t hover:bg-muted/30"
    >
      <td className="w-28 whitespace-nowrap px-3 py-2 align-top text-xs text-muted-foreground">
        {numberById.get(element.id ?? element.element_key) ?? "-"}
      </td>
      <td className={`px-3 py-2 align-top ${indent ? "pl-7" : ""}`}>
        <button
          type="button"
          className="text-left font-medium hover:underline"
          onClick={() => setSelected(element)}
        >
          {element.name}
        </button>
        <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
          {element.description || ""}
        </p>
      </td>
      <td className="px-3 py-2 align-top text-xs">
        {KIND_LABELS[element.kind] ?? element.kind}
      </td>
      <td className="px-3 py-2 align-top text-xs">{element.domain || "-"}</td>
      <td className="px-3 py-2 align-top text-xs text-muted-foreground">
        {element.section_no || "-"}
      </td>
      <td className="px-3 py-2 align-top text-xs">
        {element.fields?.length ?? 0}
      </td>
    </tr>
  )

  return (
    <div className="grid gap-4 xl:h-[calc(100vh-15rem)] xl:grid-cols-[minmax(0,1fr)_380px]">
      <Card className="flex min-h-0 min-w-0 flex-col overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <div>
            <CardTitle className="text-base">设计要素</CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              共 {elements.length} 个，当前显示 {filtered.length} 个
            </p>
          </div>
          <div className="flex gap-2">
            {parsing && (
              <Button
                type="button"
                variant="destructive"
                onClick={cancel}
                disabled={cancelMutation.isPending}
              >
                <Square className="size-4" />
                {cancelMutation.isPending ? "停止中..." : "停止解析"}
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              onClick={parse}
              disabled={parseMutation.isPending || busy}
            >
              <RefreshCw
                className={`size-4 ${
                  parseMutation.isPending || parsing ? "animate-spin" : ""
                }`}
              />
              {parseMutation.isPending || parsing
                ? "解析中..."
                : structureParsed
                  ? "重新解析"
                  : "解析文档"}
            </Button>
            {busy && !parsing && (
              <span className="self-center text-xs text-muted-foreground">
                一致性分析运行中，完成后可重新解析
              </span>
            )}
            <Button type="button" onClick={openCreate}>
              <Plus className="size-4" />
              新建要素
            </Button>
          </div>
        </CardHeader>
        <CardContent className="min-h-0 flex-1 space-y-3 overflow-y-auto">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-56 flex-1">
              <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索名称、编号、描述"
                className="pl-8"
              />
            </div>
            <select
              value={kind}
              onChange={(event) => setKind(event.target.value)}
              aria-label="类型过滤"
              className="h-9 rounded-md border border-input bg-transparent px-2 text-sm"
            >
              <option value="all">全部类型</option>
              {kinds.map((item) => (
                <option key={item} value={item}>
                  {KIND_LABELS[item] ?? item}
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
            <p className="text-sm text-muted-foreground">加载设计要素...</p>
          )}
          {isError && (
            <p className="text-sm text-destructive">设计要素加载失败</p>
          )}

          {!isLoading && !isError && (
            <div className="overflow-hidden rounded-lg border">
              <table className="w-full text-sm">
                <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="w-28 whitespace-nowrap px-3 py-2 font-medium">
                      编号
                    </th>
                    <th className="px-3 py-2 font-medium">名称</th>
                    <th className="px-3 py-2 font-medium">类型</th>
                    <th className="px-3 py-2 font-medium">域</th>
                    <th className="px-3 py-2 font-medium">章节</th>
                    <th className="px-3 py-2 font-medium">字段</th>
                  </tr>
                </thead>
                <tbody>
                  {grouped.modules.map((module) => (
                    <Fragment key={module.id ?? module.element_key}>
                      {row(module)}
                      {(grouped.children.get(module.code ?? "") ?? []).map(
                        (child) => row(child, true),
                      )}
                    </Fragment>
                  ))}
                  {grouped.orphans.length > 0 && (
                    <>
                      <tr className="border-t bg-muted/40">
                        <td
                          colSpan={6}
                          className="px-3 py-2 text-xs font-medium text-muted-foreground"
                        >
                          未关联父模块的子模块
                        </td>
                      </tr>
                      {grouped.orphans.map((child) => row(child))}
                    </>
                  )}
                  {grouped.others.length > 0 && (
                    <>
                      <tr className="border-t bg-muted/40">
                        <td
                          colSpan={6}
                          className="px-3 py-2 text-xs font-medium text-muted-foreground"
                        >
                          接口 / 数据表 / 页面 / 约束等其他要素
                        </td>
                      </tr>
                      {grouped.others.map((item) => row(item))}
                    </>
                  )}
                  {filtered.length === 0 && (
                    <tr>
                      <td
                        colSpan={6}
                        className="px-3 py-8 text-center text-sm text-muted-foreground"
                      >
                        {structureParsed
                          ? "没有符合条件的设计要素"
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

      <ElementDetailPanel
        element={selected}
        number={
          selected
            ? numberById.get(selected.id ?? selected.element_key)
            : undefined
        }
        onEdit={() => {
          if (!selected) return
          setEditing(selected)
          setFormOpen(true)
        }}
        onDelete={() => setDeleteOpen(true)}
      />

      <ElementFormDialog
        analysisId={analysisId}
        open={formOpen}
        element={editing}
        onOpenChange={(open) => {
          setFormOpen(open)
          if (!open) setEditing(null)
        }}
        onSaved={() => setSelected(null)}
      />

      <ElementDeleteDialog
        analysisId={analysisId}
        element={selected}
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
