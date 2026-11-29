interface RelationBadgeProps {
  relation: string
}

const LABELS: Record<string, string> = {
  satisfy: "满足",
  partial: "部分",
  contradict: "冲突",
  uncertain: "不确定",
}

const CLASSES: Record<string, string> = {
  satisfy: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  partial: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  contradict: "bg-destructive/15 text-destructive",
  uncertain: "bg-muted text-muted-foreground",
}

export function RelationBadge({ relation }: RelationBadgeProps) {
  return (
    <span
      className={`inline-block shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium ${
        CLASSES[relation] ?? CLASSES.uncertain
      }`}
    >
      {LABELS[relation] ?? relation}
    </span>
  )
}
