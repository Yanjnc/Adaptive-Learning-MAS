/**
 * 系统日志页的数据层（#8 D）：结构化日志的筛选与分页。
 *
 * 与 guide.ts 分开：那边是教学组（看孩子、安排孩子），这里只读系统事件——
 * 变化原因不同，合并会让两页互相牵制。请求仍走同一个 `apiRequest`。
 */

import { apiRequest } from './http'

/** 合法级别只有三档；字符串而非联合类型，后端加了新级别页面也不必改。 */
export type LogLevel = 'info' | 'warning' | 'error'

/** 一行系统日志：字段与后端 `system_logs` 表一一对应。 */
export interface SystemLogEntry {
  id: number
  /** 落库时间（UTC ISO）；后端按 id 倒序下发，前端按本机时区显示。 */
  ts: string
  /** info / warning / error。 */
  level: string
  /** 事件名，如 provider_error / question_degraded / tutor_degraded / http_5xx。 */
  event: string
  /** 摘要：给指导者看的一句话。 */
  message: string
  /** 详情：原因或补充说明，点行展开才看。 */
  detail: string | null
  /** 来源：provider / coordinator / tutor / http / corpus … */
  source: string
}

/** 一页日志：`total` 是筛选后的总数，翻页靠它与 `offset` 算。 */
export interface LogPage {
  items: SystemLogEntry[]
  total: number
  limit: number
  offset: number
}

/** 筛选条件：空串表示「全部」，与后端「缺省即不过滤」同一口径。 */
export interface LogFilters {
  level: string
  event: string
  source: string
  limit: number
  offset: number
}

/**
 * 读一页日志。
 *
 * 查询串自己拼：`event` / `source` 是开放取值（后端按字符串精确匹配），
 * 拼进 URL 前逐个 `encodeURIComponent`，中文或空格不会把请求拼坏。
 */
export async function loadLogs(filters: LogFilters): Promise<LogPage> {
  const params: string[] = []
  if (filters.level !== '') params.push(`level=${encodeURIComponent(filters.level)}`)
  if (filters.event !== '') params.push(`event=${encodeURIComponent(filters.event)}`)
  if (filters.source !== '') params.push(`source=${encodeURIComponent(filters.source)}`)
  params.push(`limit=${filters.limit}`, `offset=${filters.offset}`)
  return apiRequest<LogPage>(`/guide/logs?${params.join('&')}`)
}
