import type { DesignElement } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { useDeleteElement } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

interface ElementDeleteDialogProps {
  analysisId: string
  element: DesignElement | null
  open: boolean
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}

export function ElementDeleteDialog({
  analysisId,
  element,
  open,
  onOpenChange,
  onDeleted,
}: ElementDeleteDialogProps) {
  const deleteMutation = useDeleteElement()
  const { showErrorToast, showSuccessToast } = useCustomToast()

  const confirm = () => {
    if (!element?.id) return
    deleteMutation.mutate(
      { analysisId, elementId: element.id },
      {
        onSuccess: () => {
          showSuccessToast("设计要素已删除")
          onOpenChange(false)
          onDeleted?.()
        },
        onError: (error) =>
          showErrorToast(error instanceof Error ? error.message : "删除失败"),
      },
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>删除设计要素</DialogTitle>
          <DialogDescription>
            将删除「{element?.name}」及其映射边。该操作不可撤销。
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={deleteMutation.isPending}
          >
            取消
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={confirm}
            disabled={deleteMutation.isPending}
          >
            {deleteMutation.isPending ? "删除中..." : "确认删除"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
