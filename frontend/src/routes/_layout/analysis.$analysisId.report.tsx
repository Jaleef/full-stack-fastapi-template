import { Link, createFileRoute } from "@tanstack/react-router"
import { FileSpreadsheet, FileText, ListChecks, Layers } from "lucide-react"

import { ExportMenu } from "@/components/Analysis/ExportMenu"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  useAnalysis,
  useElements,
  useFindings,
  useMappings,
  useUnits,
} from "@/hooks/useAnalysis"

export const Route = createFileRoute("/_layout/analysis/$analysisId/report")({
  component: ReportPage,
  head: () => ({
    meta: [{ title: "导出报告" }],
  }),
})

function ReportPage() {
  const { analysisId } = Route.useParams()
  const { data: analysis } = useAnalysis(analysisId)
  const { data: units = [] } = useUnits(analysisId)
  const { data: elements = [] } = useElements(analysisId)
  const { data: findings = [] } = useFindings(analysisId)
  const { data: mappings = [] } = useMappings(analysisId)

  const categories = new Map<string, number>()
  for (const unit of units) {
    const key = unit.category || "other"
    categories.set(key, (categories.get(key) ?? 0) + 1)
  }
  const kinds = new Map<string, number>()
  for (const element of elements) {
    kinds.set(element.kind, (kinds.get(element.kind) ?? 0) + 1)
  }
  const severities = new Map<string, number>()
  for (const finding of findings) {
    severities.set(finding.severity, (severities.get(finding.severity) ?? 0) + 1)
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-3">
          <div>
            <CardTitle className="text-base">导出报告</CardTitle>
            <p className="mt-1 text-sm text-muted-foreground">
              Markdown 报告包含需求单元、设计要素、问题清单、映射与解析审计；
              CSV 导出问题清单。
            </p>
          </div>
          {analysis?.id && <ExportMenu analysisId={analysis.id} />}
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 sm:grid-cols-4">
            <Summary label="需求单元" value={units.length} icon={ListChecks} />
            <Summary label="设计要素" value={elements.length} icon={Layers} />
            <Summary
              label="问题"
              value={findings.length}
              icon={FileText}
            />
            <Summary
              label="映射"
              value={mappings.length}
              icon={FileSpreadsheet}
            />
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">需求单元</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p className="text-muted-foreground">
              共 {units.length} 条，覆盖 {categories.size} 个分类。
            </p>
            {[...categories.entries()].slice(0, 8).map(([key, value]) => (
              <div key={key} className="flex justify-between border-t pt-1">
                <span>{key}</span>
                <span className="text-muted-foreground">{value}</span>
              </div>
            ))}
            <Button asChild variant="outline" size="sm">
              <Link
                to="/analysis/$analysisId/requirements"
                params={{ analysisId }}
              >
                查看需求单元
              </Link>
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">设计要素</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p className="text-muted-foreground">
              共 {elements.length} 个，覆盖 {kinds.size} 种类型。
            </p>
            {[...kinds.entries()].slice(0, 8).map(([key, value]) => (
              <div key={key} className="flex justify-between border-t pt-1">
                <span>{key}</span>
                <span className="text-muted-foreground">{value}</span>
              </div>
            ))}
            <Button asChild variant="outline" size="sm">
              <Link to="/analysis/$analysisId/design" params={{ analysisId }}>
                查看设计要素
              </Link>
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">一致性分析</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p className="text-muted-foreground">
              共 {findings.length} 个问题、{mappings.length} 条映射。
            </p>
            {[...severities.entries()].map(([key, value]) => (
              <div key={key} className="flex justify-between border-t pt-1">
                <span>{key}</span>
                <span className="text-muted-foreground">{value}</span>
              </div>
            ))}
            <Button asChild variant="outline" size="sm">
              <Link
                to="/analysis/$analysisId/consistency"
                params={{ analysisId }}
              >
                查看一致性分析
              </Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function Summary({
  label,
  value,
  icon: Icon,
}: {
  label: string
  value: number
  icon: typeof ListChecks
}) {
  return (
    <div className="rounded-lg border bg-muted/20 p-3">
      <Icon className="size-4 text-muted-foreground" />
      <p className="mt-2 text-2xl font-semibold">{value}</p>
      <p className="text-xs text-muted-foreground">{label}</p>
    </div>
  )
}
