import { useState } from "react"

import type {
  AtomicRequirement,
  AtomMapping,
  DesignElement,
  RequirementUnit,
} from "@/client/types.gen"
import { MatrixView } from "@/components/Analysis/MatrixView"
import { RelationBadge } from "@/components/Analysis/RelationBadge"
import {
  type AtomSource,
  useAtomSources,
  useAtoms,
  useElements,
  useMappings,
  useUnits,
} from "@/hooks/useAnalysis"

interface MappingViewProps {
  analysisId: string
}

type ViewMode = "requirement" | "design" | "matrix"

function atomUnitLabels(
  atomId: string,
  sourcesByAtom: Map<string, AtomSource[]>,
  unitById: Map<string, RequirementUnit>,
): string[] {
  const sources = sourcesByAtom.get(atomId) ?? []
  return Array.from(
    new Set(
      sources
        .map((source) => unitById.get(source.unit_id))
        .filter((unit): unit is RequirementUnit => Boolean(unit))
        .map((unit) => unit.title || unit.external_id || unit.unit_key),
    ),
  )
}

export function MappingView({ analysisId }: MappingViewProps) {
  const [mode, setMode] = useState<ViewMode>("requirement")
  const [domain, setDomain] = useState("")
  const { data: units = [] } = useUnits(analysisId)
  const { data: atoms = [] } = useAtoms(analysisId)
  const { data: elements = [] } = useElements(analysisId)
  const { data: mappings = [] } = useMappings(analysisId)
  const { data: sources = [] } = useAtomSources(analysisId)

  const unitById = new Map(
    (units as RequirementUnit[]).map((unit) => [unit.id ?? "", unit]),
  )
  const atomById = new Map(
    (atoms as AtomicRequirement[]).map((atom) => [atom.id ?? "", atom]),
  )
  const elementById = new Map(
    (elements as DesignElement[]).map((element) => [element.id ?? "", element]),
  )
  const sourcesByAtom = new Map<string, AtomSource[]>()
  for (const source of sources) {
    sourcesByAtom.set(source.atom_id, [
      ...(sourcesByAtom.get(source.atom_id) ?? []),
      source,
    ])
  }
  const mappingsByAtom = new Map<string, AtomMapping[]>()
  for (const mapping of mappings as AtomMapping[]) {
    mappingsByAtom.set(mapping.atom_id, [
      ...(mappingsByAtom.get(mapping.atom_id) ?? []),
      mapping,
    ])
  }
  const mappingsByElement = new Map<string, AtomMapping[]>()
  for (const mapping of mappings as AtomMapping[]) {
    mappingsByElement.set(mapping.element_id, [
      ...(mappingsByElement.get(mapping.element_id) ?? []),
      mapping,
    ])
  }
  const sourcesByUnit = new Map<string, AtomSource[]>()
  for (const source of sources) {
    sourcesByUnit.set(source.unit_id, [
      ...(sourcesByUnit.get(source.unit_id) ?? []),
      source,
    ])
  }
  const domains = Array.from(
    new Set(
      (elements as DesignElement[])
        .map((element) => element.domain)
        .filter((value): value is string => Boolean(value)),
    ),
  ).sort()

  if (mappings.length === 0) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">
          暂无原子—要素映射。运行完整语义分析后会在这里展示多对多关系。
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {[
          ["requirement", "按需求"],
          ["design", "按设计"],
          ["matrix", "矩阵"],
        ].map(([value, label]) => (
          <button
            key={value}
            type="button"
            onClick={() => setMode(value as ViewMode)}
            className={`rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
              mode === value
                ? "border-primary bg-primary text-primary-foreground"
                : "hover:bg-accent"
            }`}
          >
            {label}
          </button>
        ))}
        {mode === "matrix" && domains.length > 0 && (
          <select
            value={domain}
            onChange={(event) => setDomain(event.target.value)}
            aria-label="矩阵域过滤"
            className="ml-auto h-8 rounded-md border border-input bg-transparent px-2 text-xs"
          >
            <option value="">全部域</option>
            {domains.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        )}
      </div>

      {mode === "matrix" ? (
        <MatrixView analysisId={analysisId} domain={domain || undefined} />
      ) : mode === "requirement" ? (
        <div className="space-y-3">
          {(units as RequirementUnit[]).map((unit) => {
            const unitSources = sourcesByUnit.get(unit.id ?? "") ?? []
            const unitAtoms = Array.from(
              new Set(unitSources.map((source) => source.atom_id)),
            )
              .map((atomId) => atomById.get(atomId))
              .filter((atom): atom is AtomicRequirement => Boolean(atom))
            if (unitAtoms.length === 0) return null

            return (
              <div key={unit.id ?? unit.unit_key} className="rounded-lg border">
                <div className="border-b bg-muted/30 px-3 py-2">
                  <p className="text-sm font-medium">
                    {unit.title || unit.external_id || unit.unit_key}
                  </p>
                  <p className="text-[11px] text-muted-foreground">
                    {unit.external_id || unit.unit_key} ·{" "}
                    {unit.section_no ?? "-"}
                  </p>
                </div>
                <div className="divide-y">
                  {unitAtoms.map((atom) => (
                    <div key={atom.id ?? atom.text} className="px-3 py-2">
                      <p className="text-sm">{atom.text}</p>
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {(mappingsByAtom.get(atom.id ?? "") ?? []).map(
                          (mapping) => {
                            const element = elementById.get(mapping.element_id)
                            return (
                              <span
                                key={mapping.id ?? mapping.element_id}
                                className="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px]"
                              >
                                <RelationBadge relation={mapping.relation} />
                                {element?.name ?? mapping.element_id}
                              </span>
                            )
                          },
                        )}
                        {(mappingsByAtom.get(atom.id ?? "") ?? []).length ===
                          0 && (
                          <span className="text-[11px] text-muted-foreground">
                            无设计映射
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )
          })}
        </div>
      ) : (
        <div className="space-y-3">
          {(elements as DesignElement[]).map((element) => {
            const elementMappings =
              mappingsByElement.get(element.id ?? "") ?? []
            if (elementMappings.length === 0) return null
            return (
              <div
                key={element.id ?? element.element_key}
                className="rounded-lg border"
              >
                <div className="border-b bg-muted/30 px-3 py-2">
                  <p className="text-sm font-medium">{element.name}</p>
                  <p className="text-[11px] text-muted-foreground">
                    {element.kind} · {element.code ?? "-"} ·{" "}
                    {element.domain ?? "-"}
                  </p>
                </div>
                <div className="divide-y">
                  {elementMappings.map((mapping) => {
                    const atom = atomById.get(mapping.atom_id)
                    const labels = atomUnitLabels(
                      mapping.atom_id,
                      sourcesByAtom,
                      unitById,
                    )
                    return (
                      <div
                        key={mapping.id ?? mapping.atom_id}
                        className="flex flex-wrap items-start gap-2 px-3 py-2"
                      >
                        <RelationBadge relation={mapping.relation} />
                        <div className="min-w-0 flex-1">
                          <p className="text-sm">
                            {atom?.text ?? mapping.atom_id}
                          </p>
                          <p className="text-[11px] text-muted-foreground">
                            {labels.length > 0
                              ? `来源：${labels.join("、")}`
                              : "来源单元未知"}
                          </p>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
