import { useRouterState } from "@tanstack/react-router"
import {
  Download,
  FileSearch,
  FolderKanban,
  Layers,
  LayoutDashboard,
  ListChecks,
} from "lucide-react"

import { SidebarAppearance } from "@/components/Common/Appearance"
import { Logo } from "@/components/Common/Logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
} from "@/components/ui/sidebar"
import { type Item, Main } from "./Main"

function useAnalysisId(): string | null {
  const pathname = useRouterState({
    select: (state) => state.location.pathname,
  })
  const match = pathname.match(/^\/analysis\/([^/]+)/)
  return match?.[1] ?? null
}

export function AppSidebar() {
  const analysisId = useAnalysisId()
  const items: Item[] = [
    { icon: FolderKanban, title: "项目管理", path: "/projects" },
    { icon: LayoutDashboard, title: "工作台", path: "/" },
    ...(analysisId
      ? [
          {
            icon: ListChecks,
            title: "需求单元",
            path: `/analysis/${analysisId}/requirements`,
          },
          {
            icon: Layers,
            title: "设计要素",
            path: `/analysis/${analysisId}/design`,
          },
          {
            icon: FileSearch,
            title: "一致性分析",
            path: `/analysis/${analysisId}/consistency`,
          },
          {
            icon: Download,
            title: "导出报告",
            path: `/analysis/${analysisId}/report`,
          },
        ]
      : []),
  ]

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="px-4 py-6 group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:items-center">
        <Logo variant="responsive" />
      </SidebarHeader>
      <SidebarContent>
        <Main items={items} />
      </SidebarContent>
      <SidebarFooter>
        <SidebarAppearance />
      </SidebarFooter>
    </Sidebar>
  )
}

export default AppSidebar
