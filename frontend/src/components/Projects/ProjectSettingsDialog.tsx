import { useEffect, useState } from "react"

import type { Project } from "@/client/types.gen"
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
import { useDeleteProject, useUpdateProject } from "@/hooks/useProjects"

interface ProjectSettingsDialogProps {
  open: boolean
  project: Project
  onOpenChange: (open: boolean) => void
  onDeleted: () => void
}

export function ProjectSettingsDialog({
  open,
  project,
  onOpenChange,
  onDeleted,
}: ProjectSettingsDialogProps) {
  const [name, setName] = useState(project.name)
  const [description, setDescription] = useState(project.description ?? "")
  const updateMutation = useUpdateProject()
  const deleteMutation = useDeleteProject()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const projectId = project.id ?? ""

  useEffect(() => {
    setName(project.name)
    setDescription(project.description ?? "")
  }, [project])

  const save = () => {
    if (!projectId) return
    updateMutation.mutate(
      { projectId, name: name.trim(), description: description.trim() },
      {
        onSuccess: () => {
          showSuccessToast("项目已更新")
          onOpenChange(false)
        },
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "更新失败"),
      },
    )
  }

  const remove = () => {
    if (!projectId) return
    if (
      !window.confirm(
        "删除项目会一并删除项目文档，历史分析会保留。确定删除吗？",
      )
    ) {
      return
    }
    deleteMutation.mutate(projectId, {
      onSuccess: () => {
        showSuccessToast("项目已删除")
        onOpenChange(false)
        onDeleted()
      },
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "删除失败"),
    })
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>项目设置</DialogTitle>
          <DialogDescription>改名、改说明，或删除整个项目。</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <Input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="项目名"
          />
          <Input
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="项目说明"
          />
        </div>
        <DialogFooter className="gap-2">
          <Button
            type="button"
            variant="destructive"
            onClick={remove}
            disabled={deleteMutation.isPending}
          >
            删除项目
          </Button>
          <Button
            type="button"
            onClick={save}
            disabled={updateMutation.isPending || !name.trim()}
          >
            {updateMutation.isPending ? "保存中..." : "保存"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
