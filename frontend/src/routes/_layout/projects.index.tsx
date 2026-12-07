import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { ProjectList } from "@/components/Projects/ProjectList"

export const Route = createFileRoute("/_layout/projects/")({
  component: ProjectsIndexRoute,
  head: () => ({
    meta: [{ title: "项目管理" }],
  }),
})

function ProjectsIndexRoute() {
  const navigate = useNavigate()
  return (
    <ProjectList
      onOpen={(projectId) =>
        navigate({ to: "/projects/$projectId", params: { projectId } })
      }
    />
  )
}
