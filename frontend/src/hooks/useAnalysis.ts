// 分析相关查询与变更 hooks。

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { AnalysesService } from "@/client"
import type {
  Analysis,
  Body_analyses_create_analysis,
} from "@/client/types.gen"

const ANALYSES_KEY = ["analyses"] as const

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
        queryClient.invalidateQueries({
          queryKey: ["analysis", data.id],
        })
      }
      queryClient.invalidateQueries({ queryKey: ANALYSES_KEY })
    },
  })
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

/** 获取问题清单。 */
export function useFindings(_analysisId: string) {
  return useQuery({
    queryKey: ["findings", _analysisId],
    queryFn: async () => {
      const data = await AnalysesService.listFindings({
        path: { analysis_id: _analysisId },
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
      const data = await fetch(
        `/api/v1/findings/${params.findingId}?status=${encodeURIComponent(
          params.status,
        )}${params.note ? `&note=${encodeURIComponent(params.note)}` : ""}`,
        { method: "PATCH" },
      )
      if (!data.ok) {
        throw new Error(`更新失败：${data.status}`)
      }
      return data.json()
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["findings"] })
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
      const data = await fetch(
        `/api/v1/mappings/${params.mappingId}?review_status=${encodeURIComponent(
          params.reviewStatus,
        )}${
          params.reviewNote
            ? `&review_note=${encodeURIComponent(params.reviewNote)}`
            : ""
        }`,
        { method: "PATCH" },
      )
      if (!data.ok) {
        throw new Error(`复核失败：${data.status}`)
      }
      return data.json()
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mappings"] })
    },
  })
}
