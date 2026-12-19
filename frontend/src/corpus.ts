/**
 * 教材语料与图谱构建（#8 B）的数据层：上传文件、列草案、接受/拒绝、查片段。
 *
 * 上传走 JSON + base64（后端不引入 multipart）：浏览器用 FileReader 把文件读成
 * data URL，再去掉前缀只发正文。请求本身仍走 `apiRequest`，错误形状两端一致。
 */

import { apiRequest } from './http'

/** 草案类型：知识点 / 先修边 / 教材片段 / 映射。 */
export type CorpusDraftKind = 'knowledge_point' | 'edge' | 'fragment' | 'mapping'

/** 草案审核状态。 */
export type CorpusDraftStatus = 'pending' | 'accepted' | 'rejected'

/** 新知识点题包状态：未生成 / 待审核 / 已启用 / 已拒绝。 */
export type PointPackageStatus = 'missing' | 'pending' | 'accepted' | 'rejected'

/** 一条草案；`payload` 的形状随 kind 变化，字段名照 design §4.B 的契约。 */
export interface CorpusDraft {
  id: number
  upload_id: number
  kind: CorpusDraftKind
  payload: Record<string, unknown>
  status: CorpusDraftStatus
  created_at: string
  reviewed_at: string | null
}

export interface CorpusUploadResult {
  upload_id: number
  filename: string
  /** true 表示模型没给出可用草案、片段是按标题行切出来的确定性兜底。 */
  degraded: boolean
  drafts: CorpusDraft[]
}

export interface CorpusUploadSummary {
  id: number
  filename: string
  created_at: string
  draft_count: number
  pending_count: number
}

export interface CorpusUploads {
  items: CorpusUploadSummary[]
  total: number
}

export interface CorpusDrafts {
  items: CorpusDraft[]
  total: number
}

/** 接受结果：入库了什么、要不要刷新图谱、草案的新状态。 */
export interface CorpusAcceptResult {
  draft_id: number
  kind: CorpusDraftKind
  status: CorpusDraftStatus
  message: string
  already_in_graph: boolean
  needs_graph_refresh: boolean
  reviewed_at: string
}

export interface CorpusFragment {
  id: number
  upload_id: number
  title: string
  text: string
  created_at: string
  knowledge_point_ids: string[]
}

export interface CorpusFragments {
  items: CorpusFragment[]
  total: number
}

export interface PointPackageQuestion {
  id?: string
  stem: string
  answer: number
  difficulty: string
}

export interface PointPackageBand {
  terms: number[]
  max_operand: number
  max_result: number
}

export interface PointPackagePayload {
  example: { id?: string; stem: string; explanation: string }
  questions: PointPackageQuestion[]
  difficulty_bands: Record<string, PointPackageBand>
}

export interface CorpusPointPackage {
  knowledge_point_id: string
  knowledge_point_name: string
  status: PointPackageStatus
  payload: PointPackagePayload | null
  created_at: string | null
  reviewed_at: string | null
}

export interface PointPackages {
  items: CorpusPointPackage[]
  total: number
}

export interface PointPackageAcceptResult {
  knowledge_point_id: string
  status: PointPackageStatus
  message: string
  needs_graph_refresh: boolean
  reviewed_at: string
}

/** 上传一份教材/课表文件；扩展名与抽文本失败的校验都在后端，错误直接可读。 */
export async function uploadCorpusFile(file: File): Promise<CorpusUploadResult> {
  const content_base64 = await readAsBase64(file)
  return apiRequest<CorpusUploadResult>('/guide/corpus/uploads', {
    method: 'POST',
    body: { filename: file.name, content_base64 },
  })
}

export async function listCorpusUploads(): Promise<CorpusUploadSummary[]> {
  return (await apiRequest<CorpusUploads>('/guide/corpus/uploads')).items
}

export async function listCorpusDrafts(uploadId: number): Promise<CorpusDraft[]> {
  return (await apiRequest<CorpusDrafts>(`/guide/corpus/uploads/${uploadId}/drafts`)).items
}

/** 接受草案；请求体本身就是指导者改过的字段（平铺，覆盖 payload 同名字段），无修改传空对象。 */
export async function acceptCorpusDraft(
  draftId: number,
  overrides: Record<string, string>,
): Promise<CorpusAcceptResult> {
  return apiRequest<CorpusAcceptResult>(`/guide/corpus/drafts/${draftId}/accept`, {
    method: 'POST',
    body: overrides,
  })
}

export async function rejectCorpusDraft(
  draftId: number,
): Promise<{ draft_id: number; status: CorpusDraftStatus; reviewed_at: string }> {
  return apiRequest(`/guide/corpus/drafts/${draftId}/reject`, { method: 'POST' })
}

export async function listCorpusFragments(pointId: string | null): Promise<CorpusFragment[]> {
  const query =
    pointId === null ? '' : `?knowledge_point_id=${encodeURIComponent(pointId)}`
  return (await apiRequest<CorpusFragments>(`/guide/corpus/fragments${query}`)).items
}

export async function listPointPackages(): Promise<CorpusPointPackage[]> {
  return (await apiRequest<PointPackages>('/guide/corpus/knowledge-points')).items
}

export async function generatePointPackage(pointId: string): Promise<CorpusPointPackage> {
  return apiRequest<CorpusPointPackage>(
    `/guide/corpus/knowledge-points/${encodeURIComponent(pointId)}/package`,
    { method: 'POST' },
  )
}

export async function acceptPointPackage(pointId: string): Promise<PointPackageAcceptResult> {
  return apiRequest<PointPackageAcceptResult>(
    `/guide/corpus/knowledge-points/${encodeURIComponent(pointId)}/package/accept`,
    { method: 'POST', body: {} },
  )
}

export async function rejectPointPackage(
  pointId: string,
): Promise<{ knowledge_point_id: string; status: PointPackageStatus; reviewed_at: string }> {
  return apiRequest(
    `/guide/corpus/knowledge-points/${encodeURIComponent(pointId)}/package/reject`,
    { method: 'POST' },
  )
}

/** FileReader 读 data URL；去掉 `data:...;base64,` 前缀就是后端要的正文。 */
function readAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result
      if (typeof result !== 'string') {
        reject(new Error('读取文件失败'))
        return
      }
      const comma = result.indexOf(',')
      resolve(comma === -1 ? result : result.slice(comma + 1))
    }
    reader.onerror = () => reject(new Error('读取文件失败'))
    reader.readAsDataURL(file)
  })
}
