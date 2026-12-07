// 分析相关查询与变更 hooks。

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef } from "react"

import {
  AnalysesService,
  ElementsService,
  FindingsService,
  MappingsService,
  UnitsService,
} from "@/client"
import { client } from "@/client/client.gen"
import type {
  Analysis,
  AtomicRequirement,
  Body_analyses_create_analysis,
  DesignElement,
  ElementCreate,
  ElementUpdate,
  ParseDecision,
  RequirementUnit,
  UnitCreate,
  UnitUpdate,
} from "@/client/types.gen"

const ANALYSES_KEY = ["analyses"] as const

/** 结构数据：一次运行不会重写它们，只需要标记过期。 */
const STRUCTURE_KEYS = ["units", "atoms", "atom-sources", "elements"] as const

/** 结果数据：一次运行会先清空再重写，必须丢弃旧缓存，否则会闪回上一次的结果。 */
const RESULT_KEYS = ["findings", "mappings", "parse-decisions"] as const

/**
 * 是否正在执行结构解析。
 * 一致性分析运行时 status 同样是 running，必须用后端的 parsing 标记区分，
 * 否则需求/设计页会把一致性分析误显示成"解析中"。
 */
export function isParsing(analysis?: Analysis): boolean {
  return analysis?.status === "running" && analysis.stats?.parsing === true
}

async function fetchAnalysis(analysisId: string): Promise<Analysis> {
  const response = await AnalysesService.getAnalysis({
    path: { analysis_id: analysisId },
  })
  return response.data as Analysis
}

/** 获取分析列表。 */
export function useAnalyses() {
  return useQuery({
    queryKey: ANALYSES_KEY,
    queryFn: async () => {
      const data = await AnalysesService.listAnalyses()
      return data.data ?? []
    },
    refetchInterval: (query) => {
      const items = query.state.data as Analysis[] | undefined
      return items?.some((item) => item.status === "running") ? 1500 : false
    },
  })
}

/** 获取单次分析详情。 */
export function useAnalysis(analysisId: string) {
  return useQuery({
    queryKey: ["analysis", analysisId],
    queryFn: () => fetchAnalysis(analysisId),
    enabled: Boolean(analysisId),
  })
}

/** 上传两份 docx 创建分析。 */
export function useCreateAnalysis() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: Body_analyses_create_analysis) =>
      (await AnalysesService.createAnalysis({ body })).data as Analysis,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ANALYSES_KEY })
    },
  })
}

/** 使用内置样例创建分析。 */
export function useCreateSampleAnalysis() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () =>
      (await AnalysesService.createSampleAnalysis()).data as Analysis,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ANALYSES_KEY })
    },
  })
}

/** 切换抽取来源并重解析。 */
export function useUpdateAnalysisConfig() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      analysisId: string
      config: Record<string, unknown>
    }) =>
      (
        await AnalysesService.updateAnalysisConfig({
          path: { analysis_id: params.analysisId },
          body: params.config,
        })
      ).data as Analysis,
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({
        queryKey: ["analysis", variables.analysisId],
      })
    },
  })
}

/** 启动一次分析。 */
export function useStartAnalysis() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (analysisId: string) =>
      (
        await AnalysesService.startAnalysis({
          path: { analysis_id: analysisId },
        })
      ).data as Analysis,
    onSuccess: (data) => {
      if (data?.id) {
        // 后端已同步置为 running：立刻写进缓存，
        // 避免启动窗口内仍显示旧状态、进度条停在 100%、按钮可重复点击。
        queryClient.setQueryData(["analysis", data.id], data)
        // 后端会清空并重写这些结果，先丢弃旧缓存，避免旧结果闪回。
        resetResults(queryClient, data.id)
        invalidateStructure(queryClient, data.id)
      }
      queryClient.invalidateQueries({ queryKey: ANALYSES_KEY })
    },
  })
}

/**
 * 运行结束（running → 其他状态）时刷新数据，
 * 避免页面停留在上一次运行的结果上。
 */
export function useAnalysisResultRefresh(analysisId: string, status?: string) {
  const queryClient = useQueryClient()
  const previous = useRef<string | undefined>(undefined)

  useEffect(() => {
    const was = previous.current
    previous.current = status
    if (was === "running" && status && status !== "running") {
      resetResults(queryClient, analysisId)
      invalidateStructure(queryClient, analysisId)
      queryClient.invalidateQueries({ queryKey: ANALYSES_KEY })
    }
  }, [analysisId, queryClient, status])
}

/** 轮询分析进度。 */
export function useAnalysisPolling(analysisId: string) {
  return useQuery({
    queryKey: ["analysis", analysisId],
    queryFn: () => fetchAnalysis(analysisId),
    enabled: Boolean(analysisId),
    refetchInterval: (query) => {
      const data = query.state.data as Analysis | undefined
      return data?.status === "running" ? 1500 : false
    },
  })
}

function invalidateStructure(
  queryClient: ReturnType<typeof useQueryClient>,
  analysisId: string,
) {
  for (const key of STRUCTURE_KEYS) {
    queryClient.invalidateQueries({ queryKey: [key, analysisId] })
  }
}

/**
 * 丢弃上一次运行的结果缓存。
 * 挂载中的查询回到加载态，未挂载的查询下次挂载时重新拉取，
 * 因此运行结束后不会先渲染出上一轮的映射、问题与审计。
 */
function resetResults(
  queryClient: ReturnType<typeof useQueryClient>,
  analysisId: string,
) {
  for (const key of RESULT_KEYS) {
    queryClient.resetQueries({ queryKey: [key, analysisId] })
  }
}

type ParseScope = "all" | "requirements" | "design"

/** 各解析范围会重建的结构数据：点击后要清空，等解析写入新数据。 */
const SCOPE_STRUCTURE_KEYS: Record<ParseScope, readonly string[]> = {
  all: STRUCTURE_KEYS,
  requirements: ["units", "atoms", "atom-sources"],
  design: ["elements"],
}

interface ParseContext {
  previousAnalysis: Analysis | undefined
  previousLists: Array<[readonly unknown[], unknown]>
}

/** 解析接口失败（409 等）时抛错，触发回滚而不是停在"解析中"。 */
function requireAnalysis(response: {
  data?: unknown
  error?: unknown
}): Analysis {
  const data = response.data as Analysis | undefined
  if (data) return data
  const detail = (response.error as { detail?: unknown } | undefined)?.detail
  throw new Error(typeof detail === "string" ? detail : "解析启动失败")
}

/**
 * 点击解析后立刻生效：进度条回到 0、列表清空重填。
 * 不等接口返回，避免请求在途时页面看起来毫无反应。
 */
async function beginParse(
  queryClient: ReturnType<typeof useQueryClient>,
  analysisId: string,
  scope: ParseScope,
): Promise<ParseContext> {
  await queryClient.cancelQueries({ queryKey: ["analysis", analysisId] })
  const previousAnalysis = queryClient.getQueryData<Analysis>([
    "analysis",
    analysisId,
  ])
  const keys = [...SCOPE_STRUCTURE_KEYS[scope], ...RESULT_KEYS]
  const previousLists = keys.flatMap((key) =>
    queryClient.getQueriesData({ queryKey: [key, analysisId] }),
  )

  queryClient.setQueryData<Analysis | undefined>(
    ["analysis", analysisId],
    (old) =>
      old
        ? {
            ...old,
            status: "running",
            progress: 0,
            stage: "queued",
            error: null,
            finished_at: null,
            stats: {
              ...(old.stats ?? {}),
              parsing: true,
              cancelled: false,
              cancel_requested: false,
            },
          }
        : old,
  )
  for (const key of keys) {
    queryClient.setQueriesData({ queryKey: [key, analysisId] }, [])
  }
  return { previousAnalysis, previousLists }
}

/** 解析没能启动时把页面恢复到点击前。 */
function rollbackParse(
  queryClient: ReturnType<typeof useQueryClient>,
  analysisId: string,
  context: ParseContext | undefined,
) {
  if (!context) return
  if (context.previousAnalysis) {
    queryClient.setQueryData(["analysis", analysisId], context.previousAnalysis)
  }
  for (const [key, data] of context.previousLists) {
    queryClient.setQueryData(key, data)
  }
}

function invalidateAnalysisData(
  queryClient: ReturnType<typeof useQueryClient>,
  analysisId: string,
) {
  for (const key of ["analysis", ...STRUCTURE_KEYS, ...RESULT_KEYS]) {
    queryClient.invalidateQueries({ queryKey: [key, analysisId] })
  }
  queryClient.invalidateQueries({ queryKey: ANALYSES_KEY })
}

/** 执行结构解析。 */
export function useParseAnalysis() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (analysisId: string) =>
      requireAnalysis(
        await AnalysesService.parseAnalysis({
          path: { analysis_id: analysisId },
        }),
      ),
    onMutate: (analysisId: string) =>
      beginParse(queryClient, analysisId, "all"),
    onSuccess: (data) => {
      // 以后端返回的状态为准；列表由轮询和结束时的刷新填充，
      // 这里不立刻失效，否则会把还没清理的旧数据重新拉回来
      if (data?.id) queryClient.setQueryData(["analysis", data.id], data)
    },
    onError: (_error, analysisId, context) =>
      rollbackParse(queryClient, analysisId, context),
  })
}

/** 只重新解析需求单元与原子。 */
export function useParseRequirements() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (analysisId: string) =>
      requireAnalysis(
        await client.post<Analysis>({
          url: `/api/v1/analyses/${analysisId}/parse/requirements`,
        }),
      ),
    onMutate: (analysisId: string) =>
      beginParse(queryClient, analysisId, "requirements"),
    onSuccess: (data) => {
      if (data?.id) queryClient.setQueryData(["analysis", data.id], data)
    },
    onError: (_error, analysisId, context) =>
      rollbackParse(queryClient, analysisId, context),
  })
}

/** 只重新解析设计要素。 */
export function useParseDesign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (analysisId: string) =>
      requireAnalysis(
        await client.post<Analysis>({
          url: `/api/v1/analyses/${analysisId}/parse/design`,
        }),
      ),
    onMutate: (analysisId: string) =>
      beginParse(queryClient, analysisId, "design"),
    onSuccess: (data) => {
      if (data?.id) queryClient.setQueryData(["analysis", data.id], data)
    },
    onError: (_error, analysisId, context) =>
      rollbackParse(queryClient, analysisId, context),
  })
}

/** 停止当前解析。 */
export function useCancelAnalysis() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (analysisId: string) =>
      (
        await client.post<Analysis>({
          url: `/api/v1/analyses/${analysisId}/cancel`,
        })
      ).data as Analysis,
    onSuccess: (data) => {
      if (data?.id) invalidateAnalysisData(queryClient, data.id)
    },
  })
}

/** 请求停止正在执行的一致性分析。 */
export function useCancelRun() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (analysisId: string) =>
      (
        await client.post<Analysis>({
          url: `/api/v1/analyses/${analysisId}/cancel/run`,
        })
      ).data as Analysis,
    onSuccess: (data) => {
      // 停止是协作式的：状态仍是 running，等流水线退出后由刷新钩子拉回上一次的结果
      if (data?.id) {
        queryClient.setQueryData(["analysis", data.id], data)
      }
    },
  })
}

/** 新建需求单元。 */
export function useCreateUnit() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: { analysisId: string; body: UnitCreate }) =>
      (
        await UnitsService.createUnit({
          path: { analysis_id: params.analysisId },
          body: params.body,
        })
      ).data,
    onSuccess: (_data, variables) =>
      invalidateAnalysisData(queryClient, variables.analysisId),
  })
}

/** 更新需求单元。 */
export function useUpdateUnit() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      analysisId: string
      unitId: string
      body: UnitUpdate
    }) =>
      (
        await UnitsService.updateUnit({
          path: {
            analysis_id: params.analysisId,
            unit_id: params.unitId,
          },
          body: params.body,
        })
      ).data,
    onSuccess: (_data, variables) =>
      invalidateAnalysisData(queryClient, variables.analysisId),
  })
}

/** 删除需求单元。 */
export function useDeleteUnit() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: { analysisId: string; unitId: string }) =>
      (
        await UnitsService.deleteUnit({
          path: {
            analysis_id: params.analysisId,
            unit_id: params.unitId,
          },
        })
      ).data,
    onSuccess: (_data, variables) =>
      invalidateAnalysisData(queryClient, variables.analysisId),
  })
}

/** 新建设计要素。 */
export function useCreateElement() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: { analysisId: string; body: ElementCreate }) =>
      (
        await ElementsService.createElement({
          path: { analysis_id: params.analysisId },
          body: params.body,
        })
      ).data,
    onSuccess: (_data, variables) =>
      invalidateAnalysisData(queryClient, variables.analysisId),
  })
}

/** 更新设计要素。 */
export function useUpdateElement() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      analysisId: string
      elementId: string
      body: ElementUpdate
    }) =>
      (
        await ElementsService.updateElement({
          path: {
            analysis_id: params.analysisId,
            element_id: params.elementId,
          },
          body: params.body,
        })
      ).data,
    onSuccess: (_data, variables) =>
      invalidateAnalysisData(queryClient, variables.analysisId),
  })
}

/** 删除设计要素。 */
export function useDeleteElement() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: { analysisId: string; elementId: string }) =>
      (
        await ElementsService.deleteElement({
          path: {
            analysis_id: params.analysisId,
            element_id: params.elementId,
          },
        })
      ).data,
    onSuccess: (_data, variables) =>
      invalidateAnalysisData(queryClient, variables.analysisId),
  })
}

/** 原子来源。 */
export interface AtomSource {
  id?: string
  atom_id: string
  unit_id: string
  seq?: number
  span_text?: string
}

/** 获取需求单元。 */
export function useUnits(analysisId: string) {
  return useQuery({
    queryKey: ["units", analysisId],
    queryFn: async () => {
      const response = await AnalysesService.listUnits({
        path: { analysis_id: analysisId },
        query: { limit: 1000 },
      })
      return (response.data ?? []) as RequirementUnit[]
    },
    enabled: Boolean(analysisId),
  })
}

/** 获取原子需求。 */
export function useAtoms(analysisId: string) {
  return useQuery({
    queryKey: ["atoms", analysisId],
    queryFn: async () => {
      const response = await AnalysesService.listAtoms({
        path: { analysis_id: analysisId },
        query: { limit: 1000 },
      })
      return (response.data ?? []) as AtomicRequirement[]
    },
    enabled: Boolean(analysisId),
  })
}

/** 获取设计要素。 */
export function useElements(
  analysisId: string,
  refetchInterval: number | false = false,
) {
  return useQuery({
    queryKey: ["elements", analysisId],
    queryFn: async () => {
      const response = await AnalysesService.listElements({
        path: { analysis_id: analysisId },
        query: { limit: 1000 },
      })
      return (response.data ?? []) as DesignElement[]
    },
    enabled: Boolean(analysisId),
    refetchInterval,
  })
}

/** 获取块级解析判定（审计）。 */
export function useParseDecisions(
  analysisId: string,
  role?: "requirements" | "design",
) {
  return useQuery({
    queryKey: ["parse-decisions", analysisId, role ?? "all"],
    queryFn: async () => {
      const params = new URLSearchParams({ limit: "200" })
      if (role) params.set("role", role)
      const response = await client.get<ParseDecision[]>({
        url: `/api/v1/analyses/${analysisId}/parse-decisions?${params.toString()}`,
      })
      return response.data ?? []
    },
    enabled: Boolean(analysisId),
  })
}

/** 获取原子到需求单元的来源关系。 */
export function useAtomSources(
  analysisId: string,
  refetchInterval: number | false = false,
) {
  return useQuery({
    queryKey: ["atom-sources", analysisId],
    queryFn: async () => {
      const response = await client.get<AtomSource[]>({
        url: `/api/v1/analyses/${analysisId}/atom-sources`,
      })
      return response.data ?? []
    },
    enabled: Boolean(analysisId),
    refetchInterval,
  })
}

/** 获取问题清单。 */
export function useFindings(_analysisId: string) {
  return useQuery({
    queryKey: ["findings", _analysisId],
    queryFn: async () => {
      const data = await AnalysesService.listFindings({
        path: { analysis_id: _analysisId },
        query: { limit: 200 },
      })
      return data.data ?? []
    },
    enabled: Boolean(_analysisId),
  })
}

/** 获取映射列表。 */
export function useMappings(_analysisId: string) {
  return useQuery({
    queryKey: ["mappings", _analysisId],
    queryFn: async () => {
      const data = await AnalysesService.listMappings({
        path: { analysis_id: _analysisId },
        query: { limit: 1000 },
      })
      return data.data ?? []
    },
    enabled: Boolean(_analysisId),
  })
}

/** 更新问题状态。 */
export function useUpdateFinding() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      findingId: string
      status: string
      note?: string
    }) => {
      const response = await FindingsService.updateFinding({
        path: { finding_id: params.findingId },
        query: { status: params.status, note: params.note },
      })
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["findings"] })
      queryClient.invalidateQueries({ queryKey: ANALYSES_KEY })
    },
  })
}

/** 复核一条映射。 */
export function useReviewMapping() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      mappingId: string
      reviewStatus: string
      reviewNote?: string
    }) => {
      const response = await MappingsService.reviewMapping({
        path: { mapping_id: params.mappingId },
        query: {
          review_status: params.reviewStatus,
          review_note: params.reviewNote,
        },
      })
      return response.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mappings"] })
    },
  })
}
