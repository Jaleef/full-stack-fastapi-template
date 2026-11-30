export const REQUIREMENT_CATEGORY_LABELS: Record<string, string> = {
  functional: "功能",
  performance: "性能",
  interface: "接口",
  data: "数据",
  security: "安全",
  ui: "界面",
  constraint: "约束",
  other: "其他",
  clause: "条款",
}

export function requirementCategoryLabel(category?: string | null): string {
  if (!category) return "-"
  return REQUIREMENT_CATEGORY_LABELS[category] ?? category
}

export function designElementNumber(index: number): string {
  return `DES-${String(index + 1).padStart(3, "0")}`
}

/**
 * 需求单元展示编号。
 *
 * 新解析结果直接使用 REQ-001；旧数据的 `req::22` 这类内部 key
 * 兼容转换为可读编号，手工单元显示“手工”。
 */
export function requirementUnitNumber(unit: {
  unit_key: string
  order_index?: number
}): string {
  const key = unit.unit_key || ""
  if (/^REQ-\d+$/.test(key)) return key
  if (key.startsWith("manual:")) return "手工"

  const legacy = key.match(/^req::(\d+)$/)
  if (legacy) return `REQ-${legacy[1].padStart(3, "0")}`

  const index = (unit.order_index ?? 0) + 1
  return `REQ-${String(index).padStart(3, "0")}`
}
