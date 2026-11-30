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
