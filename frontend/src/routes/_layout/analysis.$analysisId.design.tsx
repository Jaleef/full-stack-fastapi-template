import { createFileRoute } from "@tanstack/react-router"

import { DesignPage } from "@/components/Design/DesignPage"

export const Route = createFileRoute("/_layout/analysis/$analysisId/design")({
  component: DesignRoute,
  head: () => ({
    meta: [{ title: "设计要素" }],
  }),
})

function DesignRoute() {
  const { analysisId } = Route.useParams()
  return <DesignPage analysisId={analysisId} />
}
