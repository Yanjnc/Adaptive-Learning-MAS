/**
 * 学习分析页的折算：答题记录 → 按日 / 按知识点的序列，知识图谱 → 可画的坐标与三态。
 *
 * 全部是从现成数据推出来的纯函数，不新增埋点也不新增端点：正确率与题量来自
 * 答题时间戳，节点三态来自掌握度与先修边。视图只负责画，口径集中在这里。
 */

import type { AnswerRecord, KnowledgeGraph, Progress } from './api'

/** 分布图与趋势图的时间窗（天）：两周够看出练习节奏，又不至于挤成一条线。 */
export const ANALYSIS_DAYS = 14

/** 一天的对错汇总；`accuracy` 为 0–1，只在有作答的日子出现。 */
export interface DailyStat {
  /** 本地日期 `YYYY-MM-DD`。 */
  day: string
  total: number
  correct: number
  accuracy: number
}

/** 一个知识点的历史正确率；`accuracy` 为 0–1。 */
export interface PointStat {
  id: string
  name: string
  total: number
  correct: number
  accuracy: number
}

/** 某天答了多少题（没有作答的日子也占一格，补 0）。 */
export interface DayCount {
  day: string
  total: number
}

/** 知识点在图上的三种状态：已掌握、在学、未解锁。 */
export type PointState = 'mastered' | 'learning' | 'locked'

/**
 * 本地日期键 `YYYY-MM-DD`。
 *
 * 后端时间戳是 UTC ISO，但「今天」「按日」对学习者说的是他自己那一天：
 * 折算一律按浏览器时区取日期，23:30 做的题不会算到第二天去。
 */
export function dayKey(value: Date | string): string {
  const date = typeof value === 'string' ? new Date(value) : value
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

/** `2026-12-09` → `12/9`：轴上只留月和日，年份在一个时间窗里没有信息量。 */
export function shortDay(day: string): string {
  const parts = day.split('-')
  if (parts.length !== 3) return day
  return `${Number(parts[1])}/${Number(parts[2])}`
}

/**
 * `YYYY-MM-DD` → 距 1970-01-01 的天数。
 *
 * 折线的横轴按真实时间间距排布：中间空了三天就该拉出三天的距离，而不是
 * 把两个练习日并排贴在一起假装连续。
 */
export function dayIndex(day: string): number {
  const parts = day.split('-')
  if (parts.length !== 3) return 0
  return Math.round(
    Date.UTC(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2])) / 86_400_000,
  )
}

/** 按本地日期把答题记录折成每日对错，按日期升序，只含有作答的日子。 */
export function dailyStats(records: readonly AnswerRecord[]): DailyStat[] {
  const buckets = new Map<string, { total: number; correct: number }>()
  for (const record of records) {
    const key = dayKey(record.answered_at)
    const bucket = buckets.get(key) ?? { total: 0, correct: 0 }
    bucket.total += 1
    if (record.correct) bucket.correct += 1
    buckets.set(key, bucket)
  }

  return [...buckets.entries()]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([day, bucket]) => ({
      day,
      total: bucket.total,
      correct: bucket.correct,
      accuracy: bucket.correct / bucket.total,
    }))
}

/**
 * 最近 `days` 天（含今天）的每日题量，从早到晚排。
 *
 * 没有作答的日子补 0 而不是跳过：断档本身就是要看的东西，跳过会把
 * 「练了三天就停了」画成一条连续上升的假趋势。
 */
export function recentCounts(
  records: readonly AnswerRecord[],
  days: number,
  today: Date = new Date(),
): DayCount[] {
  const totals = new Map(dailyStats(records).map((stat) => [stat.day, stat.total]))
  const counts: DayCount[] = []
  for (let offset = days - 1; offset >= 0; offset -= 1) {
    const date = new Date(today.getFullYear(), today.getMonth(), today.getDate() - offset)
    const key = dayKey(date)
    counts.push({ day: key, total: totals.get(key) ?? 0 })
  }
  return counts
}

/**
 * 按知识点折正确率，顺序跟随传入的图谱顺序（课程顺序）。
 *
 * 与掌握度视图的估计口径不同：这里算该知识点全部作答的正确率，是历史
 * 表现；掌握度按后端下发的算法口径（ELO + 遗忘曲线或滑动窗口）估计。
 * 两者放在不同视图里，各自的说明都要写清。
 */
export function pointStats(
  records: readonly AnswerRecord[],
  order: readonly string[],
): PointStat[] {
  const buckets = new Map<string, PointStat>()
  for (const record of records) {
    const { id, name } = record.knowledge_point
    const bucket = buckets.get(id) ?? { id, name, total: 0, correct: 0, accuracy: 0 }
    bucket.total += 1
    if (record.correct) bucket.correct += 1
    buckets.set(id, bucket)
  }

  const rank = (id: string): number => {
    const index = order.indexOf(id)
    // 图谱里没有的点（内容换过、旧记录还在）排在末尾，按首次出现的顺序。
    return index === -1 ? order.length : index
  }

  return [...buckets.values()]
    .map((bucket) => ({ ...bucket, accuracy: bucket.correct / bucket.total }))
    .sort((left, right) => rank(left.id) - rank(right.id))
}

/** 全部作答的累计正确率（0–1）；没有作答记 0。 */
export function overallAccuracy(records: readonly AnswerRecord[]): number {
  if (records.length === 0) return 0
  return records.filter((record) => record.correct).length / records.length
}

/**
 * 每个知识点的三态。
 *
 * 「未解锁」就是字面意思：先修知识点还没全部达标，路径规划根本不会选到它。
 * 反过来，先修已满足、自己还没掌握的点（含正在练的那个）算在学——它已经
 * 够得着了，只是还没练到达标。所以判定同时看掌握度与先修边：只看掌握度的话，
 * 图上画着先修边却不参与分色，三色与边会互相打架。
 */
export function pointStates(
  graph: KnowledgeGraph,
  progress: Progress,
  threshold: number,
): Map<string, PointState> {
  const mastered = new Set(
    progress.mastery
      .filter((entry) => entry.mastery !== null && entry.mastery >= threshold)
      .map((entry) => entry.knowledge_point.id),
  )

  const prerequisites = new Map<string, string[]>()
  for (const edge of graph.edges) {
    const sources = prerequisites.get(edge.target) ?? []
    sources.push(edge.source)
    prerequisites.set(edge.target, sources)
  }

  const current = progress.knowledge_point.id
  const states = new Map<string, PointState>()
  for (const entry of progress.mastery) {
    const id = entry.knowledge_point.id
    const unlocked = (prerequisites.get(id) ?? []).every((source) => mastered.has(source))
    if (mastered.has(id)) states.set(id, 'mastered')
    else if (id === current || entry.mastery !== null || unlocked) states.set(id, 'learning')
    else states.set(id, 'locked')
  }
  return states
}

/** 节点框尺寸：图谱小图的固定排版单位，视图用它居中文字。 */
export const NODE_W = 112
export const NODE_H = 30
const COL_GAP = 26
/** 行距要比节点高出一截：节点上方的「当前」标记与悬停提示都靠这段空白。 */
const ROW_H = 62
const PAD = 20

export interface LayoutNode {
  id: string
  name: string
  /** 节点框左上角。 */
  x: number
  y: number
}

export interface LayoutEdge {
  source: string
  target: string
  x1: number
  y1: number
  x2: number
  y2: number
}

export interface GraphLayout {
  width: number
  height: number
  nodes: LayoutNode[]
  edges: LayoutEdge[]
}

/**
 * 分层排版：层号取「最长先修链」，同一层按内容顺序自上而下，每列垂直居中。
 *
 * 不引入布局库：图谱只有十来个点，最长链 + 同列居中就能画清楚，边交叉也少。
 * 先修边一律从右缘连到左缘，箭头落在目标节点上，方向即学习方向。
 */
export function layoutGraph(graph: KnowledgeGraph): GraphLayout {
  const names = new Map(graph.knowledge_points.map((point) => [point.id, point.name]))
  const layers = new Map<string, number>(graph.knowledge_points.map((point) => [point.id, 0]))

  // 多轮松弛求最长链：无环图至多 V 轮收敛，比递归好读且不怕深链。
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

  const columns: string[][] = []
  for (const point of graph.knowledge_points) {
    const layer = layers.get(point.id) ?? 0
    while (columns.length <= layer) columns.push([])
    columns[layer].push(point.id)
  }

  const rows = Math.max(1, ...columns.map((column) => column.length))
  const width = PAD * 2 + columns.length * NODE_W + Math.max(0, columns.length - 1) * COL_GAP
  const height = PAD * 2 + rows * ROW_H

  const nodes: LayoutNode[] = []
  const boxes = new Map<string, LayoutNode>()
  columns.forEach((column, layer) => {
    const top = PAD + ((rows - column.length) * ROW_H) / 2
    column.forEach((id, row) => {
      const node: LayoutNode = {
        id,
        name: names.get(id) ?? id,
        x: PAD + layer * (NODE_W + COL_GAP),
        y: top + row * ROW_H,
      }
      nodes.push(node)
      boxes.set(id, node)
    })
  })

  const edges: LayoutEdge[] = []
  for (const edge of graph.edges) {
    const source = boxes.get(edge.source)
    const target = boxes.get(edge.target)
    if (source === undefined || target === undefined) continue
    edges.push({
      source: edge.source,
      target: edge.target,
      x1: source.x + NODE_W,
      y1: source.y + NODE_H / 2,
      x2: target.x,
      y2: target.y + NODE_H / 2,
    })
  }

  return { width, height, nodes, edges }
}
