import { FileText, FlaskConical, UploadCloud, X } from "lucide-react"
import { useRef, useState } from "react"

import type { Analysis } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { useCreateAnalysis, useCreateSampleAnalysis } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

interface UploadPanelProps {
  onCreated?: (analysis: Analysis) => void
}

export interface DropZoneProps {
  label: string
  hint: string
  file: File | null
  onFile: (file: File | null) => void
  disabled?: boolean
}

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

export function DropZone({
  label,
  hint,
  file,
  onFile,
  disabled,
}: DropZoneProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const { showErrorToast } = useCustomToast()

  const acceptFile = (candidate: File | undefined) => {
    if (!candidate) return
    if (!candidate.name.toLowerCase().endsWith(".docx")) {
      showErrorToast("只支持 .docx 文件")
      return
    }
    onFile(candidate)
  }

  return (
    <fieldset
      aria-label={label}
      className={`relative min-w-0 rounded-xl border-2 border-dashed p-5 transition-colors ${
        dragging
          ? "border-primary bg-primary/5"
          : "border-border hover:border-primary/50"
      } ${disabled ? "pointer-events-none opacity-60" : ""}`}
      onDragOver={(event) => {
        event.preventDefault()
        setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault()
        setDragging(false)
        acceptFile(event.dataTransfer.files[0])
      }}
    >
      <input
        ref={inputRef}
        type="file"
        accept=".docx"
        className="hidden"
        onChange={(event) => acceptFile(event.target.files?.[0])}
      />
      <div className="flex items-start gap-3">
        <div className="rounded-lg bg-muted p-2 text-muted-foreground">
          <FileText className="size-5" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">{label}</p>
          <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
          {file ? (
            <div className="mt-3 flex items-center gap-2 rounded-md bg-muted px-2 py-1.5 text-xs">
              <span className="truncate">{file.name}</span>
              <span className="shrink-0 text-muted-foreground">
                {formatSize(file.size)}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="ml-auto"
                onClick={() => onFile(null)}
                aria-label={`移除 ${label}`}
              >
                <X className="size-3.5" />
              </Button>
            </div>
          ) : (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="mt-3"
              onClick={() => inputRef.current?.click()}
            >
              <UploadCloud className="size-4" />
              选择文件
            </Button>
          )}
        </div>
      </div>
    </fieldset>
  )
}

export function UploadPanel({ onCreated }: UploadPanelProps) {
  const [requirements, setRequirements] = useState<File | null>(null)
  const [design, setDesign] = useState<File | null>(null)
  const [title, setTitle] = useState("")
  const { showErrorToast } = useCustomToast()
  const createMutation = useCreateAnalysis()
  const sampleMutation = useCreateSampleAnalysis()
  const busy = createMutation.isPending || sampleMutation.isPending

  const create = () => {
    if (!requirements || !design) {
      showErrorToast("请先选择需求文档和设计文档")
      return
    }
    createMutation.mutate(
      { requirements, design, title: title.trim() },
      {
        onSuccess: (analysis) => onCreated?.(analysis),
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "上传失败"),
      },
    )
  }

  const loadSample = () => {
    sampleMutation.mutate(undefined, {
      onSuccess: (analysis) => onCreated?.(analysis),
      onError: (error) =>
        showErrorToast(error instanceof Error ? error.message : "样例加载失败"),
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>新建一致性分析</CardTitle>
        <CardDescription>
          上传需求规格说明与设计说明，系统会先切块并展示解析统计，确认后再运行分析。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-2">
          <label htmlFor="analysis-title" className="text-sm font-medium">
            分析名称
          </label>
          <Input
            id="analysis-title"
            value={title}
            placeholder="默认取需求文件名"
            onChange={(event) => setTitle(event.target.value)}
            disabled={busy}
          />
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <DropZone
            label="需求文档"
            hint="需求规格说明 .docx"
            file={requirements}
            onFile={setRequirements}
            disabled={busy}
          />
          <DropZone
            label="设计文档"
            hint="设计说明 .docx"
            file={design}
            onFile={setDesign}
            disabled={busy}
          />
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            onClick={create}
            disabled={busy || !requirements || !design}
          >
            <UploadCloud className="size-4" />
            {createMutation.isPending ? "解析中..." : "上传并解析"}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={loadSample}
            disabled={busy}
          >
            <FlaskConical className="size-4" />
            {sampleMutation.isPending ? "加载中..." : "使用内置样例"}
          </Button>
          <p className="text-xs text-muted-foreground">
            支持拖放；只接受 .docx
          </p>
        </div>
      </CardContent>
    </Card>
  )
}
