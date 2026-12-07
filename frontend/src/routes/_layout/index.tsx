import { createFileRoute, redirect } from "@tanstack/react-router"

export const Route = createFileRoute("/_layout/")({
  // 全局工作台已下线：发起解析统一走「项目管理 → 项目工作台」，
  // 避免再产生不属于任何项目的分析。
  beforeLoad: () => {
    throw redirect({ to: "/projects" })
  },
})
