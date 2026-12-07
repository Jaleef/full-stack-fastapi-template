import { Play } from "lucide-react"
import { useState } from "react"

import type { ProjectDocument } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import useCustomToast from "@/hooks/useCustomToast"
import { useParseProject } from "@/hooks/useProjects"

interface ProjectParseDialogProps {
  open: boolean
  projectId: string
  documents: ProjectDocument[]
  onOpenChange: (open: boolean) => void
  onStarted: (analysisId: string) => void
}

export function ProjectParseDialog({
  open,
  projectId,
  documents,
  onOpenChange,
  onStarted,
}: ProjectParseDialogProps) {
  const requirements = documents.filter((item) => item.role === "requirements")
  const design = documents.filter((item) => item.role === "design")
  const [requirementsId, setRequirementsId] = useState("")
  const [designId, setDesignId] = useState("")
  const [title, setTitle] = useState("")
  const parseMutation = useParseProject()
  const { showErrorToast } = useCustomToast()

  const start = () => {
    if (!requirementsId || !designId) {
      showErrorToast("请各选一份需求文档与设计文档")
      return
    }
    parseMutation.mutate(
      {
        projectId,
        requirementsDocumentId: requirementsId,
        designDocumentId: designId,
        title: title.trim(),
      },
      {
        onSuccess: (analysis) => {
          if (!analysis.id) return
          onOpenChange(false)
          onStarted(analysis.id)
        },
        onError: (error) =>
          showErrorToast(
            error instanceof Error ? error.message : "解析启动失败",
          ),
      },
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>开始解析</DialogTitle>
          <DialogDescription>
            从项目文档里各选一份需求文档与设计文档，解析在后台执行。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <Input
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="解析名称（可选，默认取需求文件名）"
          />
          <select
            value={requirementsId}
            onChange={(event) => setRequirementsId(event.target.value)}
            aria-label="需求文档"
            className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="">选择需求文档</option>
            {requirements.map((item) => (
              <option key={item.id} value={item.id}>
                {item.filename}
              </option>
            ))}
          </select>
          <select
            value={designId}
            onChange={(event) => setDesignId(event.target.value)}
            aria-label="设计文档"
            className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="">选择设计文档</option>
            {design.map((item) => (
              <option key={item.id} value={item.id}>
                {item.filename}
              </option>
            ))}
          </select>
        </div>
        <DialogFooter>
          <Button
            type="button"
            onClick={start}
            disabled={
              parseMutation.isPending ||
              requirements.length === 0 ||
              design.length === 0
            }
          >
            <Play className="size-4" />
            {parseMutation.isPending ? "启动中..." : "开始解析"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
