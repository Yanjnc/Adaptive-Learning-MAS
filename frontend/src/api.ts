/**
 * 练习与分析两个视图共享的后端契约与取数：类型、进度加载、掌握度百分比。
 * 只收共享的；练习页私有的题目/例题/反馈类型留在各自视图里。
 */

export interface KnowledgePoint {
  id: string
  name: string
}

export interface MasteryEntry {
  knowledge_point: KnowledgePoint
  /** 0–1 的滑动窗口正确率；null 表示还没练过、没有估计。 */
  mastery: number | null
}

export interface Progress {
  knowledge_point: KnowledgePoint
  mastered_points: number
  total_points: number
  completed: boolean
  mastery: MasteryEntry[]
}

/** 掌握度达标线：权威值在后端 config.json（0.8）；API 未暴露该字段，前端取同值，改配置时两处一起动。 */
export const MASTERY_THRESHOLD = 0.8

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
