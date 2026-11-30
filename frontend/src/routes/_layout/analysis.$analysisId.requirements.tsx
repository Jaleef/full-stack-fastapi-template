import { createFileRoute } from "@tanstack/react-router"

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { useAnalysis } from "@/hooks/useAnalysis"

export const Route = createFileRoute(
  "/_layout/analysis/$analysisId/requirements",
)({
  component: RequirementsPage,
  head: () => ({
    meta: [{ title: "需求单元" }],
  }),
})

function RequirementsPage() {
  const { analysisId } = Route.useParams()
  const { data: analysis } = useAnalysis(analysisId)
  const count = analysis?.stats?.units

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">需求单元</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-sm text-muted-foreground">
          当前共 {typeof count === "number" ? count : "-"} 个需求单元。
          列表、原子详情与增删改将在 J11–J13 完成。
        </p>
      </CardContent>
    </Card>
  )
}
