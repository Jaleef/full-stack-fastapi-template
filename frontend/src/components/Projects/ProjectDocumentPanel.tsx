import { FileText, Trash2 } from "lucide-react"
import { useState } from "react"

import type { ProjectDocument } from "@/client/types.gen"
import { DropZone } from "@/components/Analysis/UploadPanel"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import useCustomToast from "@/hooks/useCustomToast"
import {
  useDeleteProjectDocument,
  useProjectDocuments,
  useUploadProjectDocument,
} from "@/hooks/useProjects"

interface ProjectDocumentPanelProps {
  projectId: string
}

const ROLE_LABELS: Record<string, string> = {
  requirements: "需求文档",
  design: "设计文档",
}

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

export function ProjectDocumentPanel({ projectId }: ProjectDocumentPanelProps) {
  const { data: documents = [], isLoading } = useProjectDocuments(projectId)
  const uploadMutation = useUploadProjectDocument()
  const deleteMutation = useDeleteProjectDocument()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [requirementsFile, setRequirementsFile] = useState<File | null>(null)
  const [designFile, setDesignFile] = useState<File | null>(null)

  const upload = (role: "requirements" | "design", file: File | null) => {
    if (!file) return
    uploadMutation.mutate(
      { projectId, file, role },
      {
        onSuccess: () => {
          showSuccessToast("文档已上传")
          if (role === "requirements") setRequirementsFile(null)
          else setDesignFile(null)
        },
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "上传失败"),
      },
    )
  }

  const remove = (document: ProjectDocument) => {
    if (!document.id) return
    deleteMutation.mutate(
      { projectId, documentId: document.id },
      {
        onSuccess: () => showSuccessToast("文档已删除"),
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "删除失败"),
      },
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">项目文档</CardTitle>
        <p className="text-xs text-muted-foreground">
          上传一次，项目下多次解析都能复用。
        </p>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 md:grid-cols-2">
          <DropZone
            label="需求文档"
            hint="需求规格说明 .docx"
            file={requirementsFile}
            onFile={setRequirementsFile}
            disabled={uploadMutation.isPending}
          />
          <DropZone
            label="设计文档"
            hint="设计说明 .docx"
            file={designFile}
            onFile={setDesignFile}
            disabled={uploadMutation.isPending}
          />
        </div>
        <div className="flex gap-2">
          <Button
            type="button"
            onClick={() => upload("requirements", requirementsFile)}
            disabled={!requirementsFile || uploadMutation.isPending}
          >
            上传需求文档
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => upload("design", designFile)}
            disabled={!designFile || uploadMutation.isPending}
          >
            上传设计文档
          </Button>
        </div>

        {isLoading && (
          <p className="text-sm text-muted-foreground">加载文档列表...</p>
        )}
        {!isLoading && documents.length === 0 && (
          <p className="text-sm text-muted-foreground">还没有上传文档。</p>
        )}
        <ul className="space-y-2">
          {documents.map((document) => (
            <li
              key={document.id}
              className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm"
            >
              <FileText className="size-4 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate">
                {document.filename}
              </span>
              <Badge variant="secondary">
                {ROLE_LABELS[document.role] ?? document.role}
              </Badge>
              <span className="text-xs text-muted-foreground">
                {formatSize(document.size ?? 0)}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="删除文档"
                onClick={() => remove(document)}
                disabled={deleteMutation.isPending}
              >
                <Trash2 className="size-3.5" />
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}
