import { MousePointerClick } from "lucide-react"

import type { DesignElement } from "@/client/types.gen"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"

interface ElementDetailPanelProps {
  element: DesignElement | null
  number?: string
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

export function ElementDetailPanel({
  element,
  number,
  onEdit,
  onDelete,
}: ElementDetailPanelProps) {
  if (!element) {
    return (
      <Card className="flex h-full min-h-[420px] flex-col border-dashed">
        <CardContent className="flex flex-1 flex-col items-center justify-center gap-2 text-center">
          <MousePointerClick className="size-6 text-muted-foreground" />
          <p className="text-sm font-medium">选择一个设计要素</p>
          <p className="text-xs text-muted-foreground">
            点击左侧名称，详情会固定显示在这里。
          </p>
        </CardContent>
      </Card>
    )
  }

  const endpoints = Array.isArray(element.attributes?.api_endpoints)
    ? element.attributes.api_endpoints.map(String)
    : []
  const tableRows = Array.isArray(element.attributes?.table_rows)
    ? element.attributes.table_rows
        .filter((item): item is Record<string, unknown> => Boolean(item))
        .map((item) => ({
          name: String(item.name ?? "-"),
          value: String(item.value ?? ""),
        }))
    : []

  return (
    <Card className="flex h-full min-h-[420px] flex-col overflow-hidden">
      <CardHeader className="shrink-0 border-b">
        <CardTitle className="text-base">{element.name}</CardTitle>
        <p className="text-xs text-muted-foreground">
          {number || "-"} · {element.kind}
        </p>
      </CardHeader>
      <CardContent className="min-h-0 flex-1 space-y-4 overflow-y-auto pt-4">
        <section className="space-y-1.5">
          <Field label="编号" value={number} />
          <Field label="父编号" value={element.parent_code} />
          <Field label="层级" value={element.level} />
          <Field label="域" value={element.domain} />
          <Field label="章节" value={element.section_no} />
          <Field label="表题" value={element.caption} />
        </section>

        <section>
          <h3 className="text-sm font-medium">描述</h3>
          <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">
            {element.description || element.raw_text || "-"}
          </p>
        </section>

        <section className="space-y-1.5">
          <h3 className="text-sm font-medium">设计与约束</h3>
          <Field label="接口" value={element.interface} />
          <Field label="输入" value={element.input} />
          <Field label="输出" value={element.output} />
          <Field label="性能" value={element.performance} />
          <Field label="约束" value={element.constraints} />
        </section>

        {endpoints.length > 0 && (
          <section>
            <h3 className="text-sm font-medium">端点</h3>
            <ul className="mt-1 space-y-1 text-xs">
              {endpoints.map((endpoint) => (
                <li key={endpoint} className="font-mono">
                  {endpoint}
                </li>
              ))}
            </ul>
          </section>
        )}

        {element.fields && element.fields.length > 0 && (
          <section>
            <h3 className="text-sm font-medium">字段</h3>
            <div className="mt-2 overflow-x-auto rounded-md border">
              <table className="w-full text-xs">
                <thead className="bg-muted/50 text-left text-muted-foreground">
                  <tr>
                    <th className="px-2 py-1.5 font-medium">字段</th>
                    <th className="px-2 py-1.5 font-medium">类型</th>
                    <th className="px-2 py-1.5 font-medium">含义</th>
                  </tr>
                </thead>
                <tbody>
                  {element.fields.map((field, index) => (
                    <tr key={`field-${index}`} className="border-t">
                      <td className="px-2 py-1.5">
                        {String(field.name ?? "-")}
                      </td>
                      <td className="px-2 py-1.5">
                        {String(field.type ?? "-")}
                      </td>
                      <td className="px-2 py-1.5">
                        {String(field.meaning ?? field.description ?? "-")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tableRows.length > 0 && (
          <section>
            <h3 className="text-sm font-medium">表格信息</h3>
            <div className="mt-2 overflow-x-auto rounded-md border">
              <table className="w-full text-xs">
                <tbody>
                  {tableRows.map((row, index) => (
                    <tr key={`row-${index}`} className="border-t">
                      <td className="w-28 px-2 py-1.5 text-muted-foreground">
                        {row.name}
                      </td>
                      <td className="px-2 py-1.5">{row.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </CardContent>
      <CardFooter className="shrink-0 gap-2 border-t">
        <Button type="button" variant="outline" size="sm" onClick={onEdit}>
          编辑要素
        </Button>
        <Button
          type="button"
          variant="destructive"
          size="sm"
          onClick={onDelete}
        >
          删除要素
        </Button>
      </CardFooter>
    </Card>
  )
}
