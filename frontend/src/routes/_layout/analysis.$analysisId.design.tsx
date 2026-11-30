import { createFileRoute } from "@tanstack/react-router"

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { useAnalysis } from "@/hooks/useAnalysis"

export const Route = createFileRoute(
  "/_layout/analysis/$analysisId/design",
)({
  component: DesignPage,
  head: () => ({
    meta: [{ title: "设计要素" }],
  }),
})

function DesignPage() {
  const { analysisId } = Route.useParams()
  const { data: analysis } = useAnalysis(analysisId)
  const count = analysis?.stats?.elements

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">设计要素</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-sm text-muted-foreground">
          当前共 {typeof count === "number" ? count : "-"} 个设计要素。
          分组、详情与增删改将在 J14–J15 完成。
        </p>
      </CardContent>
    </Card>
  )
}
