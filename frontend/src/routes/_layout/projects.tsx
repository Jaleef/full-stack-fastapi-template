import { createFileRoute, Outlet } from "@tanstack/react-router"

export const Route = createFileRoute("/_layout/projects")({
  component: ProjectsLayoutRoute,
})

function ProjectsLayoutRoute() {
  return <Outlet />
}
