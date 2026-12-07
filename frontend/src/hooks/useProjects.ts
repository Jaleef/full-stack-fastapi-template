// 项目相关查询与变更 hooks。

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { ProjectsService } from "@/client"
import type {
  Analysis,
  Project,
  ProjectDocument,
  ProjectSummary,
} from "@/client/types.gen"

const PROJECTS_KEY = ["projects"] as const

/** 项目列表：含文档数、分析数与最近状态。 */
export function useProjects() {
  return useQuery({
    queryKey: PROJECTS_KEY,
    queryFn: async () => {
      const response = await ProjectsService.listProjects()
      return (response.data ?? []) as ProjectSummary[]
    },
  })
}

/** 项目详情。 */
export function useProject(projectId: string) {
  return useQuery({
    queryKey: ["project", projectId],
    queryFn: async () => {
      const response = await ProjectsService.getProject({
        path: { project_id: projectId },
      })
      return response.data as Project
    },
    enabled: Boolean(projectId),
  })
}

/** 项目文档库。 */
export function useProjectDocuments(projectId: string) {
  return useQuery({
    queryKey: ["project-documents", projectId],
    queryFn: async () => {
      const response = await ProjectsService.listProjectDocuments({
        path: { project_id: projectId },
      })
      return (response.data ?? []) as ProjectDocument[]
    },
    enabled: Boolean(projectId),
  })
}

/** 项目下的解析历史。 */
export function useProjectAnalyses(projectId: string) {
  return useQuery({
    queryKey: ["project-analyses", projectId],
    queryFn: async () => {
      const response = await ProjectsService.listProjectAnalyses({
        path: { project_id: projectId },
      })
      return (response.data ?? []) as Analysis[]
    },
    enabled: Boolean(projectId),
  })
}

/** 项目相关的缓存刷新。 */
function invalidateProjects(
  queryClient: ReturnType<typeof useQueryClient>,
  projectId?: string,
) {
  queryClient.invalidateQueries({ queryKey: PROJECTS_KEY })
  if (!projectId) return
  queryClient.invalidateQueries({ queryKey: ["project", projectId] })
  queryClient.invalidateQueries({ queryKey: ["project-documents", projectId] })
  queryClient.invalidateQueries({ queryKey: ["project-analyses", projectId] })
}

/** 创建项目。 */
export function useCreateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: { name: string; description?: string }) =>
      (
        await ProjectsService.createProject({
          body: {
            name: body.name,
            ...(body.description === undefined
              ? {}
              : { description: body.description }),
          },
        })
      ).data as Project,
    onSuccess: () => invalidateProjects(queryClient),
  })
}

/** 修改项目。 */
export function useUpdateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      projectId: string
      name?: string
      description?: string
    }) =>
      (
        await ProjectsService.updateProject({
          path: { project_id: params.projectId },
          body: {
            ...(params.name === undefined ? {} : { name: params.name }),
            ...(params.description === undefined
              ? {}
              : { description: params.description }),
          },
        })
      ).data as Project,
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}

/** 删除项目。 */
export function useDeleteProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (projectId: string) => {
      await ProjectsService.deleteProject({
        path: { project_id: projectId },
      })
    },
    onSuccess: () => invalidateProjects(queryClient),
  })
}

/** 上传项目文档。 */
export function useUploadProjectDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      projectId: string
      file: File
      role: "requirements" | "design"
    }) =>
      (
        await ProjectsService.uploadProjectDocument({
          path: { project_id: params.projectId },
          body: { file: params.file, role: params.role },
        })
      ).data as ProjectDocument,
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}

/** 删除项目文档。 */
export function useDeleteProjectDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: { projectId: string; documentId: string }) => {
      await ProjectsService.deleteProjectDocument({
        path: {
          project_id: params.projectId,
          document_id: params.documentId,
        },
      })
    },
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}

/** 从项目文档发起解析。 */
export function useParseProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      projectId: string
      requirementsDocumentId: string
      designDocumentId: string
      title?: string
    }) =>
      (
        await ProjectsService.parseProject({
          path: { project_id: params.projectId },
          body: {
            requirements_document_id: params.requirementsDocumentId,
            design_document_id: params.designDocumentId,
            ...(params.title === undefined ? {} : { title: params.title }),
          },
        })
      ).data as Analysis,
    onSuccess: (_data, variables) =>
      invalidateProjects(queryClient, variables.projectId),
  })
}
