/**
 * 指导者端系统组「变式题审核」的数据层（#8 A）。
 *
 * 审核页要看三样东西：一页已生成的变式题（可按状态 / 知识点 / 来源筛选）、
 * 统计条（状态分布 + llm / fallback 来源占比）、以及「通过 / 屏蔽」这个写操作。
 * 请求统一走 `apiRequest`：未登录 401、非法值 422 都会以 `ApiError` 的中文
 * detail 呈现，页面不再自己猜错误含义。
 */

import type { Difficulty } from './api'
import { apiRequest } from './http'

/** 审核状态：待审核照常出给学习者，只有已屏蔽不再出。 */
export type ReviewStatus = 'pending' | 'approved' | 'blocked'

/** 变式题来源：出题智能体生成 / 例题程序化变形（降级）。 */
export type QuestionSource = 'llm' | 'fallback'

/** 审核页列表里的一道题：题面、答案、知识点、难度、来源与审核状态。 */
export interface ReviewedQuestion {
  question_id: string
  stem: string
  answer: number
  knowledge_point_id: string
  /** 后端从知识图谱换好的中文名；图谱里没有的知识点退回 ID。 */
  knowledge_point_name: string
  difficulty: Difficulty
  source: QuestionSource
  review_status: ReviewStatus
  /** 最近一次人工决定的时间（UTC ISO）；没审核过为 null。 */
  reviewed_at: string | null
}

/** 一页变式题与筛选后的总数，分页按 total 算页数。 */
export interface QuestionPage {
  items: ReviewedQuestion[]
  total: number
  limit: number
  offset: number
}

/** 统计条：总数、按状态计数、按来源计数与来源占比（0–1）。 */
export interface QuestionStats {
  total: number
  by_status: Record<ReviewStatus, number>
  by_source: Record<QuestionSource, number>
  source_ratio: Record<QuestionSource, number>
}

/** 列表筛选条件；空串表示「全部」，页面据此拼查询串。 */
export interface QuestionFilters {
  status?: ReviewStatus | ''
  knowledge_point_id?: string
  source?: QuestionSource | ''
  limit?: number
  offset?: number
}

export async function loadQuestions(filters: QuestionFilters = {}): Promise<QuestionPage> {
  const params = new URLSearchParams()
  if (filters.status) params.set('status', filters.status)
  if (filters.knowledge_point_id) params.set('knowledge_point_id', filters.knowledge_point_id)
  if (filters.source) params.set('source', filters.source)
  if (filters.limit !== undefined) params.set('limit', String(filters.limit))
  if (filters.offset !== undefined) params.set('offset', String(filters.offset))
  const query = params.toString()
  return apiRequest<QuestionPage>(`/guide/questions${query === '' ? '' : `?${query}`}`)
}

export async function loadQuestionStats(): Promise<QuestionStats> {
  return apiRequest<QuestionStats>('/guide/questions/stats')
}

/** 通过或屏蔽一道题；可重复调用（改主意），返回更新后的单项。 */
export async function reviewQuestion(
  questionId: string,
  status: 'approved' | 'blocked',
): Promise<ReviewedQuestion> {
  return apiRequest<ReviewedQuestion>(
    `/guide/questions/${encodeURIComponent(questionId)}/review`,
    { method: 'POST', body: { status } },
  )
}
