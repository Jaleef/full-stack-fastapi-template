import { useState } from "react"

import type {
  AtomicRequirement,
  AtomMapping,
  DesignElement,
  ParseDecision,
  RequirementUnit,
} from "@/client/types.gen"
import { RelationBadge } from "@/components/Analysis/RelationBadge"
import {
  type AtomSource,
  useAtomSources,
  useAtoms,
  useElements,
  useMappings,
  useParseDecisions,
  useUnits,
} from "@/hooks/useAnalysis"

interface AuditViewProps {
  analysisId: string
}

type AuditMode = "blocks" | "merges" | "links"

const VERDICT_CLASSES: Record<string, string> = {
  requirement: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  element: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  not_requirement: "bg-muted text-muted-foreground",
  not_element: "bg-muted text-muted-foreground",
}

function unitLabels(
  atomId: string,
  sourcesByAtom: Map<string, AtomSource[]>,
  unitById: Map<string, RequirementUnit>,
): string[] {
  return Array.from(
    new Set(
      (sourcesByAtom.get(atomId) ?? [])
        .map((source) => unitById.get(source.unit_id))
        .filter((unit): unit is RequirementUnit => Boolean(unit))
        .map((unit) => unit.title || unit.external_id || unit.unit_key),
    ),
  )
}

export function AuditView({ analysisId }: AuditViewProps) {
  const [mode, setMode] = useState<AuditMode>("blocks")
  const [role, setRole] = useState<"requirements" | "design">("design")
  const [verdict, setVerdict] = useState("all")
  const decisionsQuery = useParseDecisions(analysisId, role)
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

  const decisions = (decisionsQuery.data ?? []) as ParseDecision[]
  const filteredDecisions = decisions.filter(
    (decision) => verdict === "all" || decision.verdict === verdict,
  )
  const mergeGroups = (atoms as AtomicRequirement[]).filter(
    (atom) => (atom.variant_count ?? 1) > 1,
  )

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {[
          ["blocks", "块判定"],
          ["merges", "合并组"],
          ["links", "边来源"],
        ].map(([value, label]) => (
          <button
            key={value}
            type="button"
            onClick={() => setMode(value as AuditMode)}
            className={`rounded-md border px-3 py-1.5 text-xs font-medium ${
              mode === value
                ? "border-primary bg-primary text-primary-foreground"
                : "hover:bg-accent"
            }`}
          >
            {label}
          </button>
        ))}
        {mode === "blocks" && (
          <>
            <select
              value={role}
              onChange={(event) =>
                setRole(event.target.value as "requirements" | "design")
              }
              aria-label="文档角色"
              className="ml-auto h-8 rounded-md border border-input bg-transparent px-2 text-xs"
            >
              <option value="requirements">需求文档</option>
              <option value="design">设计文档</option>
            </select>
            <select
              value={verdict}
              onChange={(event) => setVerdict(event.target.value)}
              aria-label="判定结果"
              className="h-8 rounded-md border border-input bg-transparent px-2 text-xs"
            >
              <option value="all">全部判定</option>
              <option value="requirement">requirement</option>
              <option value="not_requirement">not_requirement</option>
              <option value="element">element</option>
              <option value="not_element">not_element</option>
            </select>
          </>
        )}
      </div>

      {mode === "blocks" && (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">
            {decisionsQuery.isLoading
              ? "正在加载块判定..."
              : `显示前 200 条，当前过滤后 ${filteredDecisions.length} 条。`}
          </p>
          <div className="overflow-hidden rounded-lg border">
            <table className="w-full text-xs">
              <thead className="bg-muted/50 text-left text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">判定</th>
                  <th className="px-3 py-2 font-medium">章节</th>
                  <th className="px-3 py-2 font-medium">文本</th>
                  <th className="px-3 py-2 font-medium">原因</th>
                </tr>
              </thead>
              <tbody>
                {filteredDecisions.map((decision) => (
                  <tr
                    key={`${decision.role}-${decision.block_index}`}
                    className="border-t align-top"
                  >
                    <td className="px-3 py-2">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                          VERDICT_CLASSES[decision.verdict ?? ""] ??
                          "bg-muted text-muted-foreground"
                        }`}
                      >
                        {decision.verdict}
                      </span>
                      {decision.kind && (
                        <p className="mt-1 text-[10px] text-muted-foreground">
                          {decision.kind}
                        </p>
                      )}
                    </td>
                    <td className="max-w-40 px-3 py-2 text-muted-foreground">
                      {decision.section_no ?? "-"}
                      <p className="line-clamp-2">
                        {decision.section_title ?? ""}
                      </p>
                    </td>
                    <td className="max-w-xl px-3 py-2">
                      <p className="line-clamp-3">{decision.text || "(空)"}</p>
                    </td>
                    <td className="max-w-56 px-3 py-2 text-muted-foreground">
                      {decision.reason ?? "-"}
                    </td>
                  </tr>
                ))}
                {filteredDecisions.length === 0 && (
                  <tr>
                    <td
                      colSpan={4}
                      className="px-3 py-6 text-center text-sm text-muted-foreground"
                    >
                      {decisionsQuery.isLoading
                        ? "正在加载块判定..."
                        : "暂无块判定记录"}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {mode === "merges" && (
        <div className="space-y-2">
          {mergeGroups.length === 0 && (
            <p className="text-sm text-muted-foreground">
              当前没有合并组（原子 variant_count ≤ 1）。
            </p>
          )}
          {mergeGroups.map((atom) => (
            <div
              key={atom.id ?? atom.text}
              className="rounded-lg border px-3 py-2"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[11px] font-medium">
                  合并 {atom.variant_count} 个变体
                </span>
                <span className="text-xs text-muted-foreground">
                  {atom.merge_method ?? "-"}
                </span>
              </div>
              <p className="mt-1 text-sm">{atom.text}</p>
              <p className="mt-1 text-[11px] text-muted-foreground">
                来源：
                {unitLabels(atom.id ?? "", sourcesByAtom, unitById).join(
                  "、",
                ) || "未知"}
              </p>
            </div>
          ))}
        </div>
      )}

      {mode === "links" && (
        <div className="space-y-2">
          {(mappings as AtomMapping[]).length === 0 && (
            <p className="text-sm text-muted-foreground">暂无映射边</p>
          )}
          {(mappings as AtomMapping[]).map((mapping) => {
            const atom = atomById.get(mapping.atom_id)
            const element = elementById.get(mapping.element_id)
            return (
              <div
                key={mapping.id ?? `${mapping.atom_id}-${mapping.element_id}`}
                className="rounded-lg border px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <RelationBadge relation={mapping.relation} />
                  <span className="font-medium">
                    {element?.name ?? mapping.element_id}
                  </span>
                  <span className="text-muted-foreground">
                    {mapping.method ?? "llm"} ·{" "}
                    {mapping.confidence?.toFixed(2) ?? "-"}
                  </span>
                </div>
                <p className="mt-1 text-sm">{atom?.text ?? mapping.atom_id}</p>
                <p className="mt-1 text-[11px] text-muted-foreground">
                  来源：
                  {unitLabels(mapping.atom_id, sourcesByAtom, unitById).join(
                    "、",
                  ) || "未知"}
                </p>
                {mapping.rationale && (
                  <p className="mt-1 text-xs text-muted-foreground">
                    {mapping.rationale}
                  </p>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
