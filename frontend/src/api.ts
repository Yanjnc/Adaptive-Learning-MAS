/**
 * 练习与分析两个视图共享的后端契约与取数：类型、进度加载、掌握度百分比、答疑流式。
 * 只收共享的；练习页私有的题目/例题/反馈类型留在各自视图里。
 */

import { apiRequest } from './http'

export interface KnowledgePoint {
  id: string
  name: string
}

export interface RecentAttempt {
  /** 这一次作答的题（变式题 ID）。 */
  question_id: string
  correct: boolean
  ts: string
}

/** 难度档：低/中/高，出题与答题记录共用同一套取值。 */
export type Difficulty = 'low' | 'medium' | 'high'

/** 当前生效的掌握度算法：ELO + 遗忘曲线（默认）或滑动窗口（对比基线）。 */
export type MasteryAlgorithm = 'elo' | 'sliding_window'

export interface EloParams {
  k_factor: number
  rating_scale: number
  initial_rating: number
  reference_rating: number
  half_life_days: number
  difficulty_ratings: Record<string, number>
}

/** 后端随进度下发的算法口径：前端据此渲染说明，不写死滑动窗口假设。 */
export interface MasteryModel {
  algorithm: MasteryAlgorithm
  threshold: number
  prior: number
  /** 滑动窗口 N；ELO 算法下为 null。 */
  window_size: number | null
  /** ELO + 遗忘曲线参数；滑动窗口算法下为 null。 */
  elo: EloParams | null
}

export interface MasteryEntry {
  knowledge_point: KnowledgePoint
  /** 0–1 的掌握度估计；null 表示还没练过、没有估计。 */
  mastery: number | null
  /** 中性先验：没练过时的起步估计（权威值在后端 config，随行下发）。 */
  prior: number
  /** 掌握度达标线：权威值在后端 config，随行下发，前端不写死。 */
  threshold: number
  /** 滑动窗口 N；ELO 算法下为 null。 */
  window_size: number | null
  /** 该点是否已有足够证据；不足时 mastery 只是先验。 */
  sample_sufficient: boolean
  /** 参与估计的作答，旧→新，逐条对错。 */
  recent_attempts: RecentAttempt[]
  /** ELO 能力评分；滑动窗口算法下为 null。 */
  rating: number | null
  /** 遗忘曲线记忆保持率（0–1）；滑动窗口算法下为 null。 */
  retention: number | null
  /** 是否按遗忘曲线已到期待复习（曾经达标、衰减后跌破阈值）。 */
  review_due: boolean
}

export interface Progress {
  knowledge_point: KnowledgePoint
  mastered_points: number
  total_points: number
  completed: boolean
  /** 当前掌握度算法口径（默认 ELO + 遗忘曲线）。 */
  mastery_model: MasteryModel
  mastery: MasteryEntry[]
  /** 此刻排进学习循环的那条学习任务；null 表示没有任务、由系统规划选点。 */
  task: Task | null
}

export async function fetchProgress(learnerId: string): Promise<Progress> {
  const response = await fetch('/api/progress', {
    headers: { 'X-Learner-Id': learnerId },
  })
  if (!response.ok) throw new Error(`加载进度失败（${response.status}）`)
  return (await response.json()) as Progress
}

/** 按题取回的解题步骤：答错后学习者主动「看步骤」才请求；未作答前后端回 404。 */
export interface Solution {
  solution: string
}

/** 取步骤被拒（非 2xx）：404 表示题不存在、旧题没有步骤，或这名学习者还没作答过。 */
export class SolutionError extends Error {
  readonly status: number
  /**
   * 后端响应体里的 `detail`：404 的两种语义（先作答 / 题不存在或旧题无步骤）
   * 由后端说清，界面优先照它显示；取不到时才用通用文案。
   */
  readonly detail: string | null

  constructor(status: number, detail: string | null) {
    super(`加载解题步骤失败（${status}）`)
    this.status = status
    this.detail = detail
  }
}

export async function fetchSolution(learnerId: string, questionId: string): Promise<string> {
  const response = await fetch(`/api/questions/${encodeURIComponent(questionId)}/solution`, {
    headers: { 'X-Learner-Id': learnerId },
  })
  if (!response.ok) throw new SolutionError(response.status, await readErrorDetail(response))
  const payload = (await response.json()) as Solution
  return payload.solution
}

/** 从错误响应体里取 `detail`；不是 JSON 或没有字符串 `detail` 时返回 null。 */
async function readErrorDetail(response: Response): Promise<string | null> {
  try {
    const payload = (await response.json()) as { detail?: unknown }
    return typeof payload.detail === 'string' && payload.detail !== '' ? payload.detail : null
  } catch {
    return null
  }
}

export function masteryPercent(mastery: number): number {
  return Math.round(mastery * 100)
}

/** 掌握度算法口径的短标签：视图标题或摘要里用。 */
export function masteryModelLabel(model: MasteryModel): string {
  if (model.algorithm === 'sliding_window') {
    return `滑动窗口：最近 ${model.window_size ?? '?'} 题正确率`
  }
  const halfLife = model.elo?.half_life_days
  return halfLife === undefined
    ? 'ELO 能力估计 × 遗忘曲线'
    : `ELO 能力估计 × 遗忘曲线（半衰期 ${halfLife} 天）`
}

/** 掌握度算法口径的说明文案：随进度响应下发，不写死窗口参数。 */
export function masteryModelDescription(model: MasteryModel): string {
  if (model.algorithm === 'sliding_window') {
    return `掌握度 = 最近 ${model.window_size ?? '?'} 题的正确率（滑动窗口）。答满窗口之前只算「样本不足」，中性先验不当成绩。`
  }
  const halfLife = model.elo?.half_life_days ?? '?'
  return `掌握度 = ELO 能力估计 × 遗忘曲线保持率（半衰期 ${halfLife} 天）。每答一题按对错更新能力估计，久未练习会随时间衰减。`
}

/**
 * 一条学习任务连同进度：学习者任务页、指导者任务页与练习页页首看的是同一条。
 *
 * `answered_count` 不是存下来的计数，而是布置之后在这个知识点上的作答数——
 * 后端每次都从答题记录数出来，所以三处显示的数字不会互相漂。
 */
export interface Task {
  id: number
  learner_id: string
  knowledge_point: KnowledgePoint
  target_count: number
  answered_count: number
  completed: boolean
  /** 截止时间（UTC ISO）；null 表示没设截止。 */
  due_at: string | null
  /** 布置它的指导者称呼。 */
  guide_name: string
  created_at: string
  /** 撤销时间；null 表示没撤销。学习者任务页不显示撤销过的任务。 */
  cancelled_at: string | null
}

export async function fetchTasks(learnerId: string): Promise<Task[]> {
  return apiRequest<Task[]>('/api/tasks', { headers: { 'X-Learner-Id': learnerId } })
}

/** 一条留言：指导者写给孩子的话，学习者只读。 */
export interface GuideMessage {
  id: number
  guide_name: string
  learner_id: string
  text: string
  created_at: string
}

export async function fetchMessages(learnerId: string): Promise<GuideMessage[]> {
  return apiRequest<GuideMessage[]>('/api/messages', { headers: { 'X-Learner-Id': learnerId } })
}

/**
 * 一条答题记录：题目快照、对错与作答时间（UTC ISO）。
 *
 * 学习分析的按日趋势、题量分布都由它折算——记录里本来就有时间戳，不需要
 * 另加埋点，也不需要后端起聚合端点。
 */
export interface AnswerRecord {
  question_id: string
  question_stem: string
  knowledge_point: KnowledgePoint
  difficulty: Difficulty
  answer: string
  correct: boolean
  answered_at: string
}

export async function fetchAnswers(learnerId: string): Promise<AnswerRecord[]> {
  const response = await fetch('/api/answers', {
    headers: { 'X-Learner-Id': learnerId },
  })
  if (!response.ok) throw new Error(`加载答题记录失败（${response.status}）`)
  return (await response.json()) as AnswerRecord[]
}

export interface GraphEdge {
  /** 先修知识点。 */
  source: string
  target: string
}

export interface GraphKnowledgePoint extends KnowledgePoint {
  example: { stem: string; explanation: string }
}

/** 公共内容：知识点节点 + 先修边，知识图谱视图据此排版。 */
export interface KnowledgeGraph {
  knowledge_points: GraphKnowledgePoint[]
  edges: GraphEdge[]
}

export async function fetchKnowledgeGraph(): Promise<KnowledgeGraph> {
  const response = await fetch('/api/knowledge-graph')
  if (!response.ok) throw new Error(`加载知识图谱失败（${response.status}）`)
  return (await response.json()) as KnowledgeGraph
}

/** 流式答疑的最终结果：权威正文，以及它是不是兜底提示。 */
export interface TutorStreamResult {
  text: string
  degraded: boolean
}

/** 流式答疑的请求体：与 `POST /api/tutor` 完全一致，`question_id` 为 null 即当前题。 */
export interface TutorAsk {
  message: string
  question_id: string | null
}

/** 答疑请求被拒（非 2xx）：404 表示这道题已经不在库里，与网络失败要分开说。 */
export class TutorStreamError extends Error {
  readonly status: number

  constructor(status: number) {
    super(`流式答疑失败（${status}）`)
    this.status = status
  }
}

interface SseEvent {
  name: string
  text: string
  degraded: boolean
}

/**
 * 流式答疑：每收到一片就回调 `onDelta`，返回 `done` 事件里的最终正文。
 *
 * 用 fetch + ReadableStream 而不是 EventSource：EventSource 只能发 GET，而答疑
 * 要带 JSON 请求体与匿名 ID 头。`done.text` 是权威正文——后端一旦发现模型在
 * 边说边泄题，会把整段换成兜底提示，此前收到的分片必须整体丢弃。
 */
export async function streamTutorReply(
  learnerId: string,
  ask: TutorAsk,
  onDelta: (text: string) => void,
  signal?: AbortSignal,
): Promise<TutorStreamResult> {
  const response = await fetch('/api/tutor/stream', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Learner-Id': learnerId,
    },
    body: JSON.stringify(ask),
    signal,
  })
  if (!response.ok) throw new TutorStreamError(response.status)
  if (response.body === null) throw new Error('这个浏览器不支持流式响应')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result: TutorStreamResult | null = null
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      // 事件以空行分隔；末尾没收到空行的那半条留在 buffer 里等下一块。
      let boundary = buffer.indexOf('\n\n')
      while (boundary !== -1) {
        const event = parseEvent(buffer.slice(0, boundary))
        buffer = buffer.slice(boundary + 2)
        if (event !== null) {
          if (event.name === 'delta') onDelta(event.text)
          else if (event.name === 'done') result = { text: event.text, degraded: event.degraded }
        }
        boundary = buffer.indexOf('\n\n')
      }
    }
  } finally {
    reader.releaseLock()
  }

  if (result === null) throw new Error('流式答疑没有收到收尾事件')
  return result
}

/** 解析一条 SSE 事件；只有 `event:` 与 `data:` 两种字段，其余忽略。 */
function parseEvent(block: string): SseEvent | null {
  let name = ''
  let data = ''
  for (const line of block.split('\n')) {
    if (line.startsWith('event: ')) name = line.slice('event: '.length)
    else if (line.startsWith('data: ')) data = line.slice('data: '.length)
  }
  if (name === '' || data === '') return null
  const payload = JSON.parse(data) as { text?: unknown; degraded?: unknown }
  return {
    name,
    text: typeof payload.text === 'string' ? payload.text : '',
    degraded: payload.degraded === true,
  }
}
