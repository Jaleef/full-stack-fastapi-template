import { createFileRoute } from "@tanstack/react-router"

import { ProjectDetail } from "@/components/Projects/ProjectDetail"

export const Route = createFileRoute("/_layout/projects/$projectId")({
  component: ProjectDetailRoute,
  head: () => ({
    meta: [{ title: "项目工作台" }],
  }),
})

function ProjectDetailRoute() {
  const { projectId } = Route.useParams()
  return <ProjectDetail projectId={projectId} />
}
