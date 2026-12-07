// 当前项目上下文：记住用户最近打开的项目，让"工作台"入口总能回到它。

import type { ReactNode } from "react"
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
} from "react"

const STORAGE_KEY = "app.current-project-id"

interface CurrentProjectValue {
  /** 最近打开的项目 id；没有则为 null。 */
  projectId: string | null
  /** 记住当前项目；传 null 表示清除。 */
  setProjectId: (projectId: string | null) => void
}

const CurrentProjectContext = createContext<CurrentProjectValue | null>(null)

export function CurrentProjectProvider({ children }: { children: ReactNode }) {
  const [projectId, setProjectIdState] = useState<string | null>(() => {
    if (typeof window === "undefined") return null
    return window.localStorage.getItem(STORAGE_KEY)
  })

  const setProjectId = useCallback((next: string | null) => {
    setProjectIdState(next)
    if (typeof window === "undefined") return
    if (next) window.localStorage.setItem(STORAGE_KEY, next)
    else window.localStorage.removeItem(STORAGE_KEY)
  }, [])

  const value = useMemo(
    () => ({ projectId, setProjectId }),
    [projectId, setProjectId],
  )

  return (
    <CurrentProjectContext.Provider value={value}>
      {children}
    </CurrentProjectContext.Provider>
  )
}

/** 读取当前项目；必须在 CurrentProjectProvider 内使用。 */
export function useCurrentProject(): CurrentProjectValue {
  const context = useContext(CurrentProjectContext)
  if (!context) {
    throw new Error("useCurrentProject 必须在 CurrentProjectProvider 内使用")
  }
  return context
}
