/**
 * 指导者端教学组的数据层：布置任务、AI 建议、留言与练习记录明细。
 *
 * 与 auth.ts 分开：那边管账号与会话，这边管「看孩子、安排孩子」——两件事
 * 的变化原因不同。请求本身仍走同一个 `apiRequest`，错误形状两端一致。
 */

import type { AnswerRecord, Difficulty, GuideMessage, KnowledgeGraph, Task } from './api'
import type { BoundLearner } from './auth'
import { apiRequest } from './http'

/** 指导者心里认的是名字，任务与留言表里存的是 learner_id：两页共用这一层换算。 */
export function learnerNameOf(learners: readonly BoundLearner[]): (id: string) => string {
  const names = new Map(learners.map((entry) => [entry.learner_id, entry.username]))
  return (id: string): string => names.get(id) ?? '已解绑的学习者'
}

/** 一条任务草案：AI 建议的结果，指导者改完确认才成为任务。 */
export interface TaskDraft {
  knowledge_point: { id: string; name: string }
  target_count: number
  reason: string
  /** true 表示模型没给出可用草案、这是按系统规划兜底生成的。 */
  degraded: boolean
}

/** 布置一条任务要填的东西：给谁、练哪个点、多少题、何时截止（可不填）。 */
export interface AssignTaskInput {
  learner_id: string
  knowledge_point_id: string
  target_count: number
  /** 本地时间选中的截止时刻；转成 UTC ISO 再发，后端按 UTC 排序。 */
  due_at: Date | null
}

export async function loadGuideTasks(): Promise<Task[]> {
  return apiRequest<Task[]>('/guide/tasks')
}

export async function assignTask(input: AssignTaskInput): Promise<Task> {
  return apiRequest<Task>('/guide/tasks', {
    method: 'POST',
    body: {
      learner_id: input.learner_id,
      knowledge_point_id: input.knowledge_point_id,
      target_count: input.target_count,
      due_at: input.due_at === null ? null : input.due_at.toISOString(),
    },
  })
}

export async function cancelTask(taskId: number): Promise<Task> {
  return apiRequest<Task>(`/guide/tasks/${taskId}/cancel`, { method: 'POST' })
}

/** 请 AI 起草一条任务；`scheduleNote` 是指导者填的学校进度，可空。 */
export async function draftTask(learnerId: string, scheduleNote: string): Promise<TaskDraft> {
  return apiRequest<TaskDraft>(`/guide/learners/${encodeURIComponent(learnerId)}/task-draft`, {
    method: 'POST',
    body: { schedule_note: scheduleNote },
  })
}

export async function loadSentMessages(): Promise<GuideMessage[]> {
  return apiRequest<GuideMessage[]>('/guide/messages')
}

export async function sendGuideMessage(learnerId: string, text: string): Promise<GuideMessage> {
  return apiRequest<GuideMessage>(`/guide/learners/${encodeURIComponent(learnerId)}/messages`, {
    method: 'POST',
    body: { text },
  })
}

export async function fetchLearnerAnswers(learnerId: string): Promise<AnswerRecord[]> {
  return apiRequest<AnswerRecord[]>(`/guide/learners/${encodeURIComponent(learnerId)}/answers`)
}

/**
 * 一行 agent 轨迹：trace schema v0 的 13 字段（issue #13 锁定契约）。
 *
 * 前端只读渲染，零拼装——`output_summary` 由后端生成、`degraded_reason` 在
 * outcome=degraded 时必填，界面不补全也不改写，否则「可解释性」的证据就掺了假。
 * `knowledge_point` 是知识点 ID 而非名称，显示名称要拿知识图谱端点去换。
 */
export interface AgentTrace {
  id: number
  /** 落库时间（UTC ISO）；后端按它倒序下发。 */
  ts: string
  learner_id: string
  /** v0 只有 question_gen / tutor 两种取值，用字符串而非枚举。 */
  agent: string
  question_id: string
  knowledge_point: string
  difficulty: Difficulty
  /** 重试序号，0 起。 */
  attempt: number
  /** ok / degraded / failed。 */
  outcome: string
  degraded_reason: string | null
  /** deepseek / fallback / missing_key。 */
  provider: string
  latency_ms: number
  /** 这次调用吃的是什么输入，如 question_generation / tutor_reply。 */
  input_kind: string
  output_summary: string
}

/**
 * 取 agent 轨迹时间线；`learnerId` 为 null 时看全部学习者（总览）。
 *
 * 后端默认 limit=50 且已按 ts 倒序——时间线是「刚才发生了什么」，不是完整台账，
 * 所以前端不再分页、也不重排。
 */
export async function loadAgentTraces(learnerId: string | null): Promise<AgentTrace[]> {
  const query = learnerId === null ? '' : `?learner_id=${encodeURIComponent(learnerId)}`
  return apiRequest<AgentTrace[]>(`/guide/trace${query}`)
}

/**
 * 课程顺序：先修全部在前，同层按内容顺序。
 *
 * 与后端的拓扑序同一条规则（多轮松弛求最长先修链），于是指导者选点器里的
 * 先后就是孩子实际会走的先后，不是随手排的一列。
 */
export function courseOrder(graph: KnowledgeGraph): KnowledgeGraph['knowledge_points'] {
  const layers = new Map(graph.knowledge_points.map((point) => [point.id, 0]))
  for (let round = 0; round < graph.knowledge_points.length; round += 1) {
    let changed = false
    for (const edge of graph.edges) {
      const source = layers.get(edge.source)
      const target = layers.get(edge.target)
      if (source === undefined || target === undefined) continue
      if (target < source + 1) {
        layers.set(edge.target, source + 1)
        changed = true
      }
    }
    if (!changed) break
  }
  // sort 是稳定排序：同层保持内容顺序。
  return [...graph.knowledge_points].sort(
    (left, right) => (layers.get(left.id) ?? 0) - (layers.get(right.id) ?? 0),
  )
}

/** 某个知识点的先修知识点名字，供选点器标注「先练什么」。 */
export function prerequisiteNames(graph: KnowledgeGraph, pointId: string): string[] {
  const names = new Map(graph.knowledge_points.map((point) => [point.id, point.name]))
  return graph.edges
    .filter((edge) => edge.target === pointId)
    .map((edge) => names.get(edge.source) ?? edge.source)
}
