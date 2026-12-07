import { useNavigate } from "@tanstack/react-router"
import { ArrowLeft, Layers, Play, Settings } from "lucide-react"
import { useState } from "react"

import { ProjectDocumentPanel } from "@/components/Projects/ProjectDocumentPanel"
import { ProjectParseDialog } from "@/components/Projects/ProjectParseDialog"
import { ProjectSettingsDialog } from "@/components/Projects/ProjectSettingsDialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import useCustomToast from "@/hooks/useCustomToast"
import {
  useProject,
  useProjectAnalyses,
  useProjectDocuments,
} from "@/hooks/useProjects"

interface ProjectDetailProps {
  projectId: string
}

const STATUS_LABELS: Record<string, string> = {
  parsed: "已解析",
  running: "运行中",
  done: "已完成",
  cancelled: "已取消",
  failed: "失败",
}

export function ProjectDetail({ projectId }: ProjectDetailProps) {
  const { data: project } = useProject(projectId)
  const { data: documents = [] } = useProjectDocuments(projectId)
  const { data: analyses = [], isLoading: analysesLoading } =
    useProjectAnalyses(projectId)
  const navigate = useNavigate()
  const { showSuccessToast } = useCustomToast()
  const [parseOpen, setParseOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)

  if (!project) {
    return <p className="text-sm text-muted-foreground">加载项目工作台...</p>
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => navigate({ to: "/projects" })}
          >
            <ArrowLeft className="size-4" />
            返回项目管理
          </Button>
          <p className="mt-3 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            <Layers className="size-3.5" />
            项目工作台
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">
            {project.name}
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            在这里上传文档、选择文档发起解析，并查看本项目的历次解析。
          </p>
        </div>
        <div className="flex gap-2">
          <Button type="button" onClick={() => setParseOpen(true)}>
            <Play className="size-4" />
            开始解析
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => setSettingsOpen(true)}
          >
            <Settings className="size-4" />
            项目设置
          </Button>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <ProjectDocumentPanel projectId={projectId} />
        <Card>
          <CardHeader>
            <CardTitle className="text-base">解析历史</CardTitle>
            <p className="text-xs text-muted-foreground">
              本项目发起过的每一次解析，点进去看需求单元与设计要素。
            </p>
          </CardHeader>
          <CardContent className="space-y-2">
            {analysesLoading && (
              <p className="text-sm text-muted-foreground">加载解析历史...</p>
            )}
            {!analysesLoading && analyses.length === 0 && (
              <p className="text-sm text-muted-foreground">
                还没有解析记录。上传文档后点“开始解析”。
              </p>
            )}
            {analyses.map((analysis) => (
              <button
                key={analysis.id}
                type="button"
                className="flex w-full items-center gap-2 rounded-md border px-3 py-2 text-left text-sm hover:border-primary/60"
                onClick={() => {
                  if (!analysis.id) return
                  navigate({
                    to: "/analysis/$analysisId/requirements",
                    params: { analysisId: analysis.id },
                  })
                }}
              >
                <span className="min-w-0 flex-1 truncate">
                  {analysis.title}
                </span>
                <Badge variant="secondary">
                  {analysis.status
                    ? (STATUS_LABELS[analysis.status] ?? analysis.status)
                    : "-"}
                </Badge>
              </button>
            ))}
          </CardContent>
        </Card>
      </div>

      <ProjectParseDialog
        open={parseOpen}
        projectId={projectId}
        documents={documents}
        onOpenChange={setParseOpen}
        onStarted={(analysisId) => {
          showSuccessToast("解析已开始")
          navigate({
            to: "/analysis/$analysisId/requirements",
            params: { analysisId },
          })
        }}
      />
      <ProjectSettingsDialog
        open={settingsOpen}
        project={project}
        onOpenChange={setSettingsOpen}
        onDeleted={() => navigate({ to: "/projects" })}
      />
    </div>
  )
}
