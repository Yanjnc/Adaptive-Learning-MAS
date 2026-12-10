/**
 * 指导者端系统组的 Token 统计数据层（#8 C）。
 *
 * 后端只下发三块聚合（总量 / 按 agent / 按日），界面不再自己补算或补零：
 * ``by_day`` 已由后端按 UTC 日期补齐区间内每一天，所以这里的换算只有两件——
 * 「横条多宽」与「人话叫什么名字」。请求仍走共用的 `apiRequest`。
 */

import { apiRequest } from './http'

/** 区间内的总量：调用与失败次数，以及三种 Token 数。 */
export interface TokenTotals {
  calls: number
  failed: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

/** 一个 agent 在区间内的一行；后端已按 total_tokens 倒序。 */
export interface AgentUsage {
  agent: string
  calls: number
  failed: number
  total_tokens: number
  prompt_tokens: number
  completion_tokens: number
}

/** 一天的一行；`date` 是 UTC 日期（`YYYY-MM-DD`）。 */
export interface DayUsage {
  date: string
  calls: number
  total_tokens: number
}

/** `GET /guide/token-stats` 的完整响应，与原样下发的三块聚合一一对应。 */
export interface TokenStats {
  days: number
  totals: TokenTotals
  by_agent: AgentUsage[]
  by_day: DayUsage[]
}

/** 天数切换的三档：与后端 1–90 的边界取交集，取演示时看得清的三个窗口。 */
export const USAGE_DAY_OPTIONS = [7, 30, 90] as const

export type UsageDays = (typeof USAGE_DAY_OPTIONS)[number]

/** 取最近 `days` 天的 Token 统计；未登录由后端回 401，错误形状与别的端点一致。 */
export async function loadTokenStats(days: number): Promise<TokenStats> {
  return apiRequest<TokenStats>(`/guide/token-stats?days=${days}`)
}

/** 横条宽度百分比：按本组最大值归一，取整到 1%，全 0 时宽度 0。 */
export function barPercent(value: number, max: number): number {
  if (max <= 0) return 0
  return Math.round((value / max) * 100)
}

/** 占比百分比（保留一位小数）：`42.3`。总量为 0 时给 0，不写 `NaN%`。 */
export function sharePercent(value: number, total: number): number {
  if (total <= 0) return 0
  return Math.round((value / total) * 1000) / 10
}

/** 千分位：Token 动辄上万，`12,340` 比 `12340` 好读。 */
export function formatNumber(value: number): string {
  return value.toLocaleString('zh-CN')
}

/** agent 的中文名：后端存机器名，界面说人话；没登记的新 agent 原样显示。 */
export function agentLabel(agent: string): string {
  const labels: Record<string, string> = {
    question_gen: '出题',
    tutor: 'Tutor 答疑',
    task_advice: '任务建议',
    corpus_extract: '教材语料提取',
    unknown: '未标注 agent',
  }
  return labels[agent] ?? agent
}

/**
 * `2026-12-10` → `12月10日`。
 *
 * 直接按字符串切，不经 `Date`：桶是 UTC 日期，跨时区折算会错一天（西半球会把
 * 12 月 10 日显示成 9 日），而指导者核对的是「UTC 的那一天消耗了多少」。
 */
export function dayLabel(iso: string): string {
  const [, month = '', day = ''] = iso.split('-')
  if (month === '' || day === '') return iso
  return `${Number(month)}月${Number(day)}日`
}

/** 窄处用的短日期：`12-10`，柱条多到一列一格时放得下。 */
export function shortDate(iso: string): string {
  return iso.length >= 10 ? iso.slice(5) : iso
}
