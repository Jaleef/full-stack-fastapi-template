import { useState } from "react"

import type {
  AtomMapping,
  AtomicRequirement,
  DesignElement,
  RequirementUnit,
} from "@/client/types.gen"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import type { AtomSource } from "@/hooks/useAnalysis"
import { designElementNumber, requirementUnitNumber } from "@/lib/units"

interface BipartiteMappingGraphProps {
  units: RequirementUnit[]
  atoms: AtomicRequirement[]
  elements: DesignElement[]
  mappings: AtomMapping[]
  sources: AtomSource[]
}

const RELATION_COLORS: Record<string, string> = {
  satisfy: "#059669",
  partial: "#d97706",
  conflict: "#dc2626",
  uncertain: "#6b7280",
  no_basis: "#9ca3af",
}

const ROW_HEIGHT = 52
const LEFT_X = 16
const RIGHT_X = 692
const NODE_WIDTH = 252
const CANVAS_WIDTH = 960
const TOP = 34

function shorten(text: string, length = 84): string {
  return text.length > length ? `${text.slice(0, length)}…` : text
}

export function BipartiteMappingGraph({
  units,
  atoms,
  elements,
  mappings,
  sources,
}: BipartiteMappingGraphProps) {
  const [selectedAtomId, setSelectedAtomId] = useState<string | null>(null)
  const [selectedElement, setSelectedElement] = useState<DesignElement | null>(
    null,
  )

  const mappedAtomIds = new Set(mappings.map((mapping) => mapping.atom_id))
  const mappedElementIds = new Set(
    mappings.map((mapping) => mapping.element_id),
  )
  const unitById = new Map(units.map((unit) => [unit.id ?? "", unit]))
  const elementNumberById = new Map(
    elements.map((element, index) => [
      element.id ?? element.element_key,
      designElementNumber(index),
    ]),
  )
  const sourcesByAtom = new Map<string, AtomSource[]>()
  for (const source of sources) {
    sourcesByAtom.set(source.atom_id, [
      ...(sourcesByAtom.get(source.atom_id) ?? []),
      source,
    ])
  }

  const visibleAtoms = atoms.filter((atom) => mappedAtomIds.has(atom.id ?? ""))
  const visibleElements = elements.filter((element) =>
    mappedElementIds.has(element.id ?? ""),
  )
  const height = Math.max(
    visibleAtoms.length,
    visibleElements.length,
    1,
  ) * ROW_HEIGHT + TOP * 2

  const atomPositions = new Map(
    visibleAtoms.map((atom, index) => [
      atom.id ?? "",
      TOP + index * ROW_HEIGHT + ROW_HEIGHT / 2,
    ]),
  )
  const elementPositions = new Map(
    visibleElements.map((element, index) => [
      element.id ?? "",
      TOP + index * ROW_HEIGHT + ROW_HEIGHT / 2,
    ]),
  )
  const connectedElementIds = new Set(
    mappings
      .filter((mapping) => mapping.atom_id === selectedAtomId)
      .map((mapping) => mapping.element_id),
  )

  const atomLabel = (atom: AtomicRequirement): string => {
    const source = sourcesByAtom.get(atom.id ?? "")?.[0]
    const unit = source ? unitById.get(source.unit_id) : undefined
    return unit ? requirementUnitNumber(unit) : "原子需求"
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span>点击左侧原子，高亮它映射的设计要素；点击右侧要素查看详情。</span>
        <span className="inline-flex items-center gap-1">
          <span className="size-2 rounded-full bg-emerald-600" /> satisfy
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="size-2 rounded-full bg-amber-600" /> partial
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="size-2 rounded-full bg-red-600" /> conflict
        </span>
      </div>

      <div className="max-h-[62vh] overflow-auto rounded-lg border bg-muted/10">
        <div
          className="relative"
          style={{ width: CANVAS_WIDTH, height }}
        >
          <svg
            className="absolute inset-0"
            width={CANVAS_WIDTH}
            height={height}
            aria-hidden="true"
          >
            {mappings.map((mapping) => {
              const y1 = atomPositions.get(mapping.atom_id)
              const y2 = elementPositions.get(mapping.element_id)
              if (y1 === undefined || y2 === undefined) return null
              const active = !selectedAtomId || mapping.atom_id === selectedAtomId
              return (
                <line
                  key={mapping.id ?? `${mapping.atom_id}-${mapping.element_id}`}
                  x1={LEFT_X + NODE_WIDTH}
                  y1={y1}
                  x2={RIGHT_X}
                  y2={y2}
                  stroke={RELATION_COLORS[mapping.relation] ?? "#9ca3af"}
                  strokeWidth={active && selectedAtomId ? 2.5 : 1.2}
                  opacity={active ? 0.9 : 0.12}
                />
              )
            })}
          </svg>

          <div className="absolute top-2 left-4 text-xs font-medium">
            原子需求
          </div>
          <div
            className="absolute top-2 text-xs font-medium"
            style={{ left: RIGHT_X }}
          >
            设计要素
          </div>

          {visibleAtoms.map((atom, index) => {
            const y = TOP + index * ROW_HEIGHT
            const active =
              !selectedAtomId || selectedAtomId === atom.id
            return (
              <button
                key={atom.id ?? atom.text}
                type="button"
                title={atom.text}
                onClick={() =>
                  setSelectedAtomId(
                    selectedAtomId === atom.id ? null : (atom.id ?? null),
                  )
                }
                className={`absolute rounded-md border px-2 py-1.5 text-left transition-all ${
                  selectedAtomId === atom.id
                    ? "border-primary bg-primary/10 ring-2 ring-primary"
                    : "bg-background hover:border-primary/60"
                } ${active ? "opacity-100" : "opacity-35"}`}
                style={{ left: LEFT_X, top: y, width: NODE_WIDTH }}
              >
                <div className="text-[10px] text-muted-foreground">
                  {atomLabel(atom)} · {atom.kind}
                </div>
                <div className="line-clamp-2 text-xs">{shorten(atom.text, 70)}</div>
              </button>
            )
          })}

          {visibleElements.map((element, index) => {
            const y = TOP + index * ROW_HEIGHT
            const connected = connectedElementIds.has(element.id ?? "")
            const active = !selectedAtomId || connected
            return (
              <button
                key={element.id ?? element.element_key}
                type="button"
                title={element.name}
                onClick={() => setSelectedElement(element)}
                className={`absolute rounded-md border px-2 py-1.5 text-left transition-all ${
                  connected
                    ? "border-primary bg-primary/10 ring-2 ring-primary"
                    : "bg-background hover:border-primary/60"
                } ${active ? "opacity-100" : "opacity-30"}`}
                style={{ left: RIGHT_X, top: y, width: NODE_WIDTH }}
              >
                <div className="text-[10px] text-muted-foreground">
                  {elementNumberById.get(element.id ?? element.element_key) ??
                    "-"}{" "}
                  · {element.kind}
                </div>
                <div className="line-clamp-1 text-xs font-medium">
                  {element.name}
                </div>
              </button>
            )
          })}
        </div>
      </div>

      <Dialog
        open={Boolean(selectedElement)}
        onOpenChange={(open) => {
          if (!open) setSelectedElement(null)
        }}
      >
        <DialogContent className="max-h-[80vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{selectedElement?.name}</DialogTitle>
          </DialogHeader>
          {selectedElement && (
            <div className="space-y-3 text-sm">
              <p className="text-xs text-muted-foreground">
                {elementNumberById.get(
                  selectedElement.id ?? selectedElement.element_key,
                ) ?? "-"}{" "}
                · {selectedElement.kind} · {selectedElement.domain || "-"}
              </p>
              <div>
                <span className="text-muted-foreground">功能描述：</span>
                {selectedElement.description || "-"}
              </div>
              <div className="grid grid-cols-1 gap-2">
                {[
                  ["接口", selectedElement.interface],
                  ["输入", selectedElement.input],
                  ["输出", selectedElement.output],
                  ["性能", selectedElement.performance],
                  ["约束", selectedElement.constraints],
                ].map(([label, value]) => (
                  <div key={label}>
                    <span className="text-muted-foreground">{label}：</span>
                    {value || "-"}
                  </div>
                ))}
              </div>
              <div className="text-xs text-muted-foreground">
                章节：{selectedElement.section_no || "-"}{" "}
                {selectedElement.section_title}
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}