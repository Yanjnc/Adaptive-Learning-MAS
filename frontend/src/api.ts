/**
 * 练习与分析两个视图共享的后端契约与取数：类型、进度加载、掌握度百分比、答疑流式。
 * 只收共享的；练习页私有的题目/例题/反馈类型留在各自视图里。
 */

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

export interface MasteryEntry {
  knowledge_point: KnowledgePoint
  /** 0–1 的滑动窗口正确率；null 表示还没练过、没有估计。 */
  mastery: number | null
  /** 中性先验：没练过或没练满窗口时的起步估计（权威值在后端 config，随行下发）。 */
  prior: number
  /** 掌握度达标线：权威值在后端 config，随行下发，前端不写死。 */
  threshold: number
  /** 滑动窗口 N：估计只看最近 N 题。 */
  window_size: number
  /** 该点已答题数是否已达窗口 N；不足时 mastery 只是先验。 */
  sample_sufficient: boolean
  /** 窗口内的最近作答，旧→新，逐条对错。 */
  recent_attempts: RecentAttempt[]
}

export interface Progress {
  knowledge_point: KnowledgePoint
  mastered_points: number
  total_points: number
  completed: boolean
  mastery: MasteryEntry[]
}

export async function fetchProgress(learnerId: string): Promise<Progress> {
  const response = await fetch('/api/progress', {
    headers: { 'X-Learner-Id': learnerId },
  })
  if (!response.ok) throw new Error(`加载进度失败（${response.status}）`)
  return (await response.json()) as Progress
}

export function masteryPercent(mastery: number): number {
  return Math.round(mastery * 100)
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
