import type { DesignElement } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"

interface ElementSheetProps {
  element: DesignElement | null
  open: boolean
  onOpenChange: (open: boolean) => void
  onEdit: () => void
  onDelete: () => void
}

function Field({ label, value }: { label: string; value?: string | null }) {
  return (
    <div className="flex gap-2 text-sm">
      <span className="w-20 shrink-0 text-muted-foreground">{label}</span>
      <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">
        {value || "-"}
      </span>
    </div>
  )
}

function FieldsTable({ fields }: { fields: Array<Record<string, unknown>> }) {
  if (fields.length === 0) {
    return <p className="text-sm text-muted-foreground">暂无字段</p>
  }
  return (
    <div className="overflow-x-auto rounded-md border">
      <table className="w-full text-xs">
        <thead className="bg-muted/50 text-left text-muted-foreground">
          <tr>
            <th className="px-2 py-1.5 font-medium">字段</th>
            <th className="px-2 py-1.5 font-medium">类型</th>
            <th className="px-2 py-1.5 font-medium">含义</th>
          </tr>
        </thead>
        <tbody>
          {fields.map((field, index) => (
            <tr key={`field-${index}`} className="border-t">
              <td className="px-2 py-1.5">{String(field.name ?? "-")}</td>
              <td className="px-2 py-1.5">{String(field.type ?? "-")}</td>
              <td className="px-2 py-1.5">
                {String(field.meaning ?? field.description ?? "-")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function ElementSheet({
  element,
  open,
  onOpenChange,
  onEdit,
  onDelete,
}: ElementSheetProps) {
  if (!element) return null
  const endpoints = Array.isArray(element.attributes?.api_endpoints)
    ? element.attributes.api_endpoints.map(String)
    : []

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{element.name}</SheetTitle>
          <SheetDescription>
            {element.kind} · {element.code || element.element_key}
          </SheetDescription>
        </SheetHeader>

        <div className="space-y-4 px-4 pb-4">
          <section className="space-y-1.5">
            <Field label="编号" value={element.code} />
            <Field label="父编号" value={element.parent_code} />
            <Field label="层级" value={element.level} />
            <Field label="域" value={element.domain} />
            <Field label="章节" value={element.section_no} />
            <Field label="表题" value={element.caption} />
          </section>

          <section className="space-y-1.5">
            <h3 className="text-sm font-medium">描述</h3>
            <p className="whitespace-pre-wrap text-sm text-muted-foreground">
              {element.description || element.raw_text || "-"}
            </p>
          </section>

          {(element.interface ||
            element.input ||
            element.output ||
            element.performance ||
            element.constraints) && (
            <section className="space-y-1.5">
              <h3 className="text-sm font-medium">设计与约束</h3>
              <Field label="接口" value={element.interface} />
              <Field label="输入" value={element.input} />
              <Field label="输出" value={element.output} />
              <Field label="性能" value={element.performance} />
              <Field label="约束" value={element.constraints} />
            </section>
          )}

          {endpoints.length > 0 && (
            <section>
              <h3 className="text-sm font-medium">端点</h3>
              <ul className="mt-1 space-y-1 text-sm">
                {endpoints.map((endpoint) => (
                  <li key={endpoint} className="font-mono text-xs">
                    {endpoint}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {element.fields && element.fields.length > 0 && (
            <section>
              <h3 className="text-sm font-medium">字段</h3>
              <div className="mt-2">
                <FieldsTable fields={element.fields} />
              </div>
            </section>
          )}

          {element.narrative && (
            <section>
              <h3 className="text-sm font-medium">相邻叙述</h3>
              <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">
                {element.narrative}
              </p>
            </section>
          )}
        </div>

        <SheetFooter>
          <div className="flex gap-2">
            <Button type="button" variant="outline" onClick={onEdit}>
              编辑要素
            </Button>
            <Button type="button" variant="destructive" onClick={onDelete}>
              删除要素
            </Button>
          </div>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
