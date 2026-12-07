import { FolderPlus, Layers } from "lucide-react"
import { useState } from "react"

import type { ProjectSummary } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import useCustomToast from "@/hooks/useCustomToast"
import { useCreateProject, useProjects } from "@/hooks/useProjects"

interface ProjectListProps {
  onOpen: (projectId: string) => void
}

const STATUS_LABELS: Record<string, string> = {
  parsed: "已解析",
  running: "运行中",
  done: "已完成",
  cancelled: "已取消",
  failed: "失败",
}

export function ProjectList({ onOpen }: ProjectListProps) {
  const { data: projects = [], isLoading } = useProjects()
  const createMutation = useCreateProject()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")

  const create = () => {
    if (!name.trim()) {
      showErrorToast("请填写项目名")
      return
    }
    createMutation.mutate(
      { name: name.trim(), description: description.trim() },
      {
        onSuccess: (project) => {
          showSuccessToast("项目已创建")
          setCreating(false)
          setName("")
          setDescription("")
          if (project.id) onOpen(project.id)
        },
        onError: (error) =>
          showErrorToast(
            error instanceof Error ? error.message : "创建项目失败",
          ),
      },
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            <Layers className="size-3.5" />
            Projects
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">
            项目管理
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            选择已有项目，或新建项目后在项目里上传文档并发起解析。
          </p>
        </div>
        <Button type="button" onClick={() => setCreating((value) => !value)}>
          <FolderPlus className="size-4" />
          新建项目
        </Button>
      </div>

      {creating && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">新建项目</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <Input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="项目名，如：XXX 需求规格"
              disabled={createMutation.isPending}
            />
            <Input
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="项目说明（可选）"
              disabled={createMutation.isPending}
            />
            <div className="flex gap-2">
              <Button
                type="button"
                onClick={create}
                disabled={createMutation.isPending}
              >
                {createMutation.isPending ? "创建中..." : "创建项目"}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => setCreating(false)}
              >
                取消
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {isLoading && (
        <p className="text-sm text-muted-foreground">加载项目列表...</p>
      )}

      {!isLoading && projects.length === 0 && (
        <p className="text-sm text-muted-foreground">
          还没有项目，点右上角“新建项目”开始。
        </p>
      )}

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {projects.map((project: ProjectSummary) => (
          <Card
            key={project.id}
            className="cursor-pointer transition-colors hover:border-primary/60"
            onClick={() => onOpen(project.id)}
          >
            <CardHeader>
              <CardTitle className="text-base">{project.name}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              {project.description && (
                <p className="line-clamp-2 text-xs">{project.description}</p>
              )}
              <p className="text-xs">
                文档 {project.document_count} 份 · 解析 {project.analysis_count}{" "}
                次
              </p>
              {project.last_status && (
                <p className="text-xs">
                  最近状态：
                  {STATUS_LABELS[project.last_status] ?? project.last_status}
                </p>
              )}
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="mt-2 w-full"
                onClick={(event) => {
                  event.stopPropagation()
                  onOpen(project.id)
                }}
              >
                进入工作台
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  )
}
