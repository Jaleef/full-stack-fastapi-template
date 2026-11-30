import type { RequirementUnit } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { useDeleteUnit } from "@/hooks/useAnalysis"
import useCustomToast from "@/hooks/useCustomToast"

interface UnitDeleteDialogProps {
  analysisId: string
  unit: RequirementUnit | null
  open: boolean
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}

export function UnitDeleteDialog({
  analysisId,
  unit,
  open,
  onOpenChange,
  onDeleted,
}: UnitDeleteDialogProps) {
  const deleteMutation = useDeleteUnit()
  const { showErrorToast, showSuccessToast } = useCustomToast()

  const confirm = () => {
    if (!unit?.id) return
    deleteMutation.mutate(
      { analysisId, unitId: unit.id },
      {
        onSuccess: () => {
          showSuccessToast("需求单元已删除")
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
          <DialogTitle>删除需求单元</DialogTitle>
          <DialogDescription>
            将删除「{unit?.title || unit?.external_id || unit?.unit_key}
            」及其原子来源。 该操作不可撤销。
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
