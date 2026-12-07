import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { ProjectList } from "@/components/Projects/ProjectList"

export const Route = createFileRoute("/_layout/projects")({
  component: ProjectsRoute,
  head: () => ({
    meta: [{ title: "项目管理" }],
  }),
})

function ProjectsRoute() {
  const navigate = useNavigate()
  return (
    <ProjectList
      onOpen={(projectId) =>
        navigate({ to: "/projects/$projectId", params: { projectId } })
      }
    />
  )
}
