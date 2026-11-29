import { Download, FileSpreadsheet, FileText } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import useCustomToast from "@/hooks/useCustomToast"

interface ExportMenuProps {
  analysisId: string
}

function filenameFromHeader(header: string | null, fallback: string): string {
  if (!header) return fallback
  const encoded = header.match(/filename\*=UTF-8''([^;]+)/i)
  if (encoded?.[1]) {
    try {
      return decodeURIComponent(encoded[1])
    } catch {
      return fallback
    }
  }
  const plain = header.match(/filename="?([^";]+)"?/i)
  return plain?.[1] ?? fallback
}

export function ExportMenu({ analysisId }: ExportMenuProps) {
  const [exporting, setExporting] = useState<"md" | "csv" | null>(null)
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const download = async (format: "md" | "csv") => {
    setExporting(format)
    try {
      const base = import.meta.env.VITE_API_URL ?? ""
      const response = await fetch(
        `${base}/api/v1/analyses/${analysisId}/export?format=${format}`,
      )
      if (!response.ok) {
        throw new Error(`导出失败：${response.status}`)
      }
      const blob = await response.blob()
      const fallback = `analysis-${analysisId.slice(0, 8)}.${format}`
      const filename = filenameFromHeader(
        response.headers.get("content-disposition"),
        fallback,
      )
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement("a")
      anchor.href = url
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
      showSuccessToast(`已导出 ${filename}`)
    } catch (error) {
      showErrorToast(error instanceof Error ? error.message : "导出失败")
    } finally {
      setExporting(null)
    }
  }

  return (
    <div className="flex flex-wrap gap-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={Boolean(exporting)}
        onClick={() => download("md")}
      >
        <FileText className="size-4" />
        {exporting === "md" ? "导出中..." : "Markdown"}
      </Button>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={Boolean(exporting)}
        onClick={() => download("csv")}
      >
        <FileSpreadsheet className="size-4" />
        {exporting === "csv" ? "导出中..." : "CSV"}
      </Button>
      {exporting === null && (
        <span className="sr-only">
          <Download className="size-4" />
        </span>
      )}
    </div>
  )
}
