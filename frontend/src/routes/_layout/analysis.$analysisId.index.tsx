import { createFileRoute, redirect } from "@tanstack/react-router"

export const Route = createFileRoute("/_layout/analysis/$analysisId/")({
  beforeLoad: ({ params }) => {
    throw redirect({
      to: "/analysis/$analysisId/consistency",
      params: { analysisId: params.analysisId },
    })
  },
})
