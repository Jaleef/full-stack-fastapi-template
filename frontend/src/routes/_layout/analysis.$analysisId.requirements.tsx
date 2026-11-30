import { createFileRoute } from "@tanstack/react-router"

import { RequirementsPage } from "@/components/Requirements/RequirementsPage"

export const Route = createFileRoute(
  "/_layout/analysis/$analysisId/requirements",
)({
  component: RequirementsRoute,
  head: () => ({
    meta: [{ title: "需求单元" }],
  }),
})

function RequirementsRoute() {
  const { analysisId } = Route.useParams()
  return <RequirementsPage analysisId={analysisId} />
}
