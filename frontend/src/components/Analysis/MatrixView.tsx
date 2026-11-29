import type { AtomMapping } from "@/client/types.gen"
import { RelationBadge } from "@/components/Analysis/RelationBadge"
import { useAtoms, useElements, useMappings } from "@/hooks/useAnalysis"

interface MatrixViewProps {
  analysisId: string
  domain?: string
}

export function MatrixView({ analysisId, domain }: MatrixViewProps) {
  const { data: atoms = [] } = useAtoms(analysisId)
  const { data: elements = [] } = useElements(analysisId)
  const { data: mappings = [] } = useMappings(analysisId)

  const visibleElements = elements
    .filter((element) => !domain || element.domain === domain)
    .slice(0, 24)
  const visibleAtoms = atoms.slice(0, 40)
  const cellMap = new Map<string, AtomMapping>(
    (mappings as AtomMapping[]).map((mapping) => [
      `${mapping.atom_id}:${mapping.element_id}`,
      mapping,
    ]),
  )

  if (visibleAtoms.length === 0) {
    return <p className="text-sm text-muted-foreground">暂无原子需求</p>
  }
  if (visibleElements.length === 0) {
    return <p className="text-sm text-muted-foreground">暂无设计要素</p>
  }

  return (
    <div className="overflow-x-auto rounded-lg border">
      <table className="min-w-full border-collapse text-xs">
        <thead>
          <tr className="bg-muted/50">
            <th className="sticky left-0 z-10 min-w-56 border-r bg-muted/50 px-3 py-2 text-left font-medium">
              原子需求
            </th>
            {visibleElements.map((element) => (
              <th
                key={element.id ?? element.element_key}
                className="max-w-28 px-2 py-2 text-left font-medium"
                title={element.name}
              >
                <span className="line-clamp-2">{element.name}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {visibleAtoms.map((atom) => (
            <tr key={atom.id ?? atom.text} className="border-t">
              <td className="sticky left-0 z-10 max-w-72 border-r bg-background px-3 py-2">
                <p className="line-clamp-2">{atom.text}</p>
                <p className="mt-0.5 text-[10px] text-muted-foreground">
                  {atom.kind}
                </p>
              </td>
              {visibleElements.map((element) => {
                const mapping = cellMap.get(`${atom.id}:${element.id}`)
                return (
                  <td
                    key={element.id ?? element.element_key}
                    className="px-2 py-2 align-top"
                  >
                    {mapping ? (
                      <RelationBadge relation={mapping.relation} />
                    ) : (
                      <span className="text-muted-foreground/40">·</span>
                    )}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {(atoms.length > 40 || elements.length > 24) && (
        <p className="border-t px-3 py-2 text-[11px] text-muted-foreground">
          矩阵最多展示 40 条原子 × 24 个要素；当前 {atoms.length} 条原子、
          {elements.length} 个要素。
        </p>
      )}
    </div>
  )
}
