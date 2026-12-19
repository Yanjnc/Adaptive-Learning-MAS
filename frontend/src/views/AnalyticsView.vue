<script setup lang="ts">
/**
 * 学习分析：同一页切换四个视图（Notion database views 的用法）——掌握度、
 * 正确率趋势、答题量与时间分布、知识图谱。
 *
 * 数据全部来自既有端点（/api/progress、/api/answers、/api/knowledge-graph），
 * 图表全是手写 CSS/SVG，不引入图表库：三张图各自只有一条序列，库的体积与
 * 配置成本换不来什么。折算口径在 src/analytics.ts。
 */

import { computed, onMounted, ref } from 'vue'

import {
  fetchAnswers,
  fetchKnowledgeGraph,
  fetchProgress,
  masteryModelDescription,
  masteryPercent,
  type AnswerRecord,
  type KnowledgeGraph,
  type Progress,
} from '../api'
import {
  ANALYSIS_DAYS,
  NODE_H,
  NODE_W,
  dailyStats,
  dayIndex,
  layoutGraph,
  overallAccuracy,
  pointStates,
  pointStats,
  recentCounts,
  shortDay,
  type PointState,
} from '../analytics'
import { getLearnerId } from '../learner'

type ViewKey = 'mastery' | 'trend' | 'volume' | 'graph'

const VIEWS: { id: ViewKey; label: string }[] = [
  { id: 'mastery', label: '掌握度' },
  { id: 'trend', label: '正确率趋势' },
  { id: 'volume', label: '答题量与时间' },
  { id: 'graph', label: '知识图谱' },
]

const STATE_LABELS: Record<PointState, string> = {
  mastered: '已掌握',
  learning: '在学',
  locked: '未解锁',
}

const learnerId = getLearnerId()
const active = ref<ViewKey>('mastery')
/** 趋势视图的口径：按日看节奏，按知识点看薄弱环节。 */
const trendBy = ref<'day' | 'point'>('day')

const progress = ref<Progress | null>(null)
const graph = ref<KnowledgeGraph | null>(null)
const records = ref<AnswerRecord[] | null>(null)
const progressError = ref('')
const graphError = ref('')
const recordsError = ref('')

onMounted(() => {
  // 三份数据各自加载：某一份取不到只影响对应的视图，不把整页打成错误。
  void loadProgress()
  void loadRecords()
  void loadGraph()
})

async function loadProgress(): Promise<void> {
  try {
    progress.value = await fetchProgress(learnerId)
    progressError.value = ''
  } catch (caught) {
    progressError.value = caught instanceof Error ? caught.message : '加载进度失败'
  }
}

async function loadRecords(): Promise<void> {
  try {
    records.value = await fetchAnswers(learnerId)
    recordsError.value = ''
  } catch (caught) {
    recordsError.value = caught instanceof Error ? caught.message : '加载答题记录失败'
  }
}

async function loadGraph(): Promise<void> {
  try {
    graph.value = await fetchKnowledgeGraph()
    graphError.value = ''
  } catch (caught) {
    graphError.value = caught instanceof Error ? caught.message : '加载知识图谱失败'
  }
}

/** 达标线权威值在后端 config，随算法口径下发（#13）：全图共用一份。 */
const threshold = computed(
  () => progress.value?.mastery_model.threshold ?? progress.value?.mastery[0]?.threshold ?? null,
)

/** 当前掌握度算法说明：口径来自后端 mastery_model，不写死滑动窗口。 */
const modelLine = computed(() => {
  const model = progress.value?.mastery_model
  if (model === undefined) return ''
  return masteryModelDescription(model)
})

/** 按知识点的历史正确率与当前掌握度口径的差别说明。 */
const comparisonNote = computed(() => {
  const model = progress.value?.mastery_model
  if (model?.algorithm === 'sliding_window') {
    return `每个知识点的历史正确率（全部作答）。掌握度视图看的是最近 ${model.window_size ?? '?'} 题，口径更严。`
  }
  if (model?.algorithm === 'elo') {
    return '每个知识点的历史正确率（全部作答）。掌握度视图是 ELO 能力估计并随时间衰减，口径不同。'
  }
  return '每个知识点的历史正确率（全部作答）。'
})

const headerLine = computed(() => {
  if (progress.value === null) return ''
  const p = progress.value
  const suffix = threshold.value === null ? '' : ` · 达标线 ${masteryPercent(threshold.value)}%`
  return `已掌握 ${p.mastered_points} / ${p.total_points} 个知识点 · 正在学：${p.knowledge_point.name}${suffix}`
})

// —— 正确率趋势 ——

const trendDays = computed(() => dailyStats(records.value ?? []).slice(-ANALYSIS_DAYS))

/** 按知识点：顺序跟课程顺序（图谱顺序），不是按正确率排——找薄弱点看的是位置。 */
const byPoint = computed(() =>
  pointStats(records.value ?? [], graph.value?.knowledge_points.map((point) => point.id) ?? []),
)

// 折线图的画布：viewBox 固定，靠 CSS 缩放，窄屏也不用重算坐标。
const CHART_W = 640
const CHART_H = 200
const PAD = { top: 18, right: 18, bottom: 26, left: 38 }
const PLOT_W = CHART_W - PAD.left - PAD.right
const PLOT_H = CHART_H - PAD.top - PAD.bottom

/** 正确率 → 画布 y：0% 在底、100% 在顶。 */
function yOf(ratio: number): number {
  return PAD.top + PLOT_H * (1 - ratio)
}

const yTicks = [0, 0.5, 1].map((value) => ({
  value,
  y: yOf(value),
  label: `${masteryPercent(value)}%`,
}))
/** 达标线的画布 y；阈值未到（进度还没加载）时为 null，模板据此不画这条线。 */
const thresholdY = computed(() => (threshold.value === null ? null : yOf(threshold.value)))

const trend = computed(() => {
  const days = trendDays.value
  if (days.length === 0) return null
  // 横轴按真实日期间距：中间空了几天，线就拉多长，不把断档压平。
  const first = dayIndex(days[0].day)
  const span = dayIndex(days[days.length - 1].day) - first
  // 日期标签抽稀到最多 7 个，否则两周的标签会叠在一起。
  const labelEvery = Math.ceil(days.length / 6)
  const points = days.map((day, index) => ({
    ...day,
    x: PAD.left + (span === 0 ? PLOT_W / 2 : ((dayIndex(day.day) - first) / span) * PLOT_W),
    y: yOf(day.accuracy),
    label: index % labelEvery === 0 || index === days.length - 1 ? shortDay(day.day) : '',
  }))
  const path = points
    .map((point, index) => `${index === 0 ? 'M' : 'L'}${point.x.toFixed(1)} ${point.y.toFixed(1)}`)
    .join(' ')
  return { points, path }
})

const trendLabel = computed(() => {
  const days = trendDays.value
  if (days.length === 0) return '按日正确率'
  const last = days[days.length - 1]
  return `按日正确率：最近一个练习日 ${last.day} 答对 ${last.correct}/${last.total} 题`
})

// —— 答题量与时间分布 ——

const recent = computed(() => recentCounts(records.value ?? [], ANALYSIS_DAYS))
const maxDaily = computed(() => Math.max(1, ...recent.value.map((day) => day.total)))
const todayTotal = computed(() => recent.value[recent.value.length - 1]?.total ?? 0)
const totalAnswers = computed(() => records.value?.length ?? 0)
const overallPct = computed(() => masteryPercent(overallAccuracy(records.value ?? [])))

/** 柱高按窗口内最大值归一，最少留 2% 让「有题」与「没题」看得出差别。 */
function barHeight(total: number): string {
  if (total === 0) return '0'
  return `${Math.max(2, (total / maxDaily.value) * 100)}%`
}

// —— 知识图谱 ——

const layout = computed(() => (graph.value === null ? null : layoutGraph(graph.value)))
const states = computed<Map<string, PointState>>(() =>
  graph.value === null || progress.value === null || threshold.value === null
    ? new Map()
    : pointStates(graph.value, progress.value, threshold.value),
)
const currentId = computed(() => progress.value?.knowledge_point.id ?? '')

function stateOf(id: string): PointState {
  return states.value.get(id) ?? 'locked'
}

const stateCounts = computed(() => {
  const counts: Record<PointState, number> = { mastered: 0, learning: 0, locked: 0 }
  for (const state of states.value.values()) counts[state] += 1
  return counts
})

/** 悬停提示：点名 + 三态 + 掌握度（没练过就没有数字）。 */
function nodeTitle(name: string, id: string): string {
  const entry = progress.value?.mastery.find((item) => item.knowledge_point.id === id)
  const state = STATE_LABELS[stateOf(id)]
  if (entry === undefined || entry.mastery === null) return `${name} · ${state}`
  const detail = `${name} · ${state} · 掌握度 ${masteryPercent(entry.mastery)}%`
  if (entry.retention === null) return detail
  return `${detail} · 保持率 ${masteryPercent(entry.retention)}%`
}

const graphLabel = computed(() => {
  const counts = stateCounts.value
  const current = progress.value?.knowledge_point.name ?? ''
  return `知识图谱：${counts.mastered} 个已掌握、${counts.learning} 个在学、${counts.locked} 个未解锁；当前在学 ${current}`
})
</script>

<template>
  <section class="analytics-page">
    <div class="page-title">学习分析</div>
    <div class="page-sub">同一页，不同视图——掌握度、正确率趋势、答题量与时间、知识图谱</div>

    <!-- 视图切换：一组互斥的普通按钮，用 aria-pressed 报状态；不套 tab 模式——
         那套要 roving tabindex 与方向键，只抄一半比不抄更糟（ADR-0002 要求 ARIA 手写补齐）。 -->
    <div class="viewbar" role="group" aria-label="学习分析视图">
      <button
        v-for="item in VIEWS"
        :key="item.id"
        type="button"
        :aria-pressed="active === item.id"
        :class="{ on: active === item.id }"
        @click="active = item.id"
      >
        {{ item.label }}
      </button>
    </div>

    <!-- 掌握度 -->
    <div v-if="active === 'mastery'">
      <p v-if="progressError" class="error">{{ progressError }}</p>
      <p v-else-if="!progress" class="loading">正在加载学习分析…</p>

      <template v-else>
        <p v-if="progress.completed" class="callout ok">
          <span class="ci">🎉</span>
          <div>全部知识点都练完啦！可以继续温故。</div>
        </p>

        <p class="tiny">{{ headerLine }}</p>
        <p v-if="modelLine" class="tiny">{{ modelLine }}</p>

        <div
          v-for="entry in progress.mastery"
          :key="entry.knowledge_point.id"
          class="barrow"
          :class="{ learning: entry.knowledge_point.id === progress?.knowledge_point.id }"
        >
          <span class="bl">{{ entry.knowledge_point.name }}</span>
          <div v-if="entry.mastery !== null" class="bar">
            <i :style="{ width: masteryPercent(entry.mastery) + '%' }"></i>
            <span class="mark" :style="{ left: entry.threshold * 100 + '%' }"></span>
          </div>
          <div v-else class="bar empty"></div>
          <span class="bv">{{ entry.mastery !== null ? masteryPercent(entry.mastery) + '%' : '—' }}</span>
          <span v-if="entry.review_due" class="tag warn">到期复习</span>
        </div>
      </template>
    </div>

    <!-- 正确率趋势 -->
    <div v-else-if="active === 'trend'">
      <div class="subbar">
        <div class="seg" role="group" aria-label="趋势口径">
          <button type="button" :class="{ on: trendBy === 'day' }" @click="trendBy = 'day'">按日</button>
          <button type="button" :class="{ on: trendBy === 'point' }" @click="trendBy = 'point'">
            按知识点
          </button>
        </div>
      </div>

      <p v-if="recordsError" class="error">{{ recordsError }}</p>
      <p v-else-if="!records" class="loading">正在加载答题记录…</p>
      <p v-else-if="records.length === 0" class="dim">
        还没有答题记录。去练习页做几道题，这里就有趋势了。
      </p>

      <template v-else>
        <template v-if="trendBy === 'day'">
          <p class="tiny">
            只画有作答的日子（近 {{ ANALYSIS_DAYS }} 个练习日）；<template v-if="threshold !== null">横虚线是
            {{ masteryPercent(threshold) }}% 达标线。</template>
          </p>
          <svg
            v-if="trend"
            class="chart"
            :viewBox="`0 0 ${CHART_W} ${CHART_H}`"
            role="img"
            :aria-label="trendLabel"
          >
            <g class="grid">
              <line
                v-for="tick in yTicks"
                :key="tick.value"
                :x1="PAD.left"
                :x2="CHART_W - PAD.right"
                :y1="tick.y"
                :y2="tick.y"
              />
              <text
                v-for="tick in yTicks"
                :key="`label-${tick.value}`"
                :x="PAD.left - 8"
                :y="tick.y + 3"
                text-anchor="end"
              >
                {{ tick.label }}
              </text>
            </g>
            <line
              v-if="thresholdY !== null"
              class="threshold"
              :x1="PAD.left"
              :x2="CHART_W - PAD.right"
              :y1="thresholdY"
              :y2="thresholdY"
            />
            <path class="trend-line" :d="trend.path" />
            <g v-for="point in trend.points" :key="point.day">
              <circle class="trend-dot" :cx="point.x" :cy="point.y" r="3.5" />
              <text class="axis-label" :x="point.x" :y="CHART_H - 8" text-anchor="middle">
                {{ point.label }}
              </text>
              <title>{{ point.day }} · 答对 {{ point.correct }}/{{ point.total }} 题 · {{ masteryPercent(point.accuracy) }}%</title>
            </g>
          </svg>
          <p v-if="trendDays.length === 1" class="tiny">
            只有一个练习日，先画一个点——多练几天就能连成趋势。
          </p>
        </template>

        <template v-else>
          <p class="tiny">{{ comparisonNote }}</p>
          <div v-for="stat in byPoint" :key="stat.id" class="barrow">
            <span class="bl">{{ stat.name }}</span>
            <div class="bar">
              <i :style="{ width: masteryPercent(stat.accuracy) + '%' }"></i>
              <span
                v-if="threshold !== null"
                class="mark"
                :style="{ left: threshold * 100 + '%' }"
              ></span>
            </div>
            <span class="bv">{{ masteryPercent(stat.accuracy) }}%</span>
            <span class="bn">{{ stat.correct }}/{{ stat.total }} 题</span>
          </div>
        </template>
      </template>
    </div>

    <!-- 答题量与时间分布 -->
    <div v-else-if="active === 'volume'">
      <p v-if="recordsError" class="error">{{ recordsError }}</p>
      <p v-else-if="!records" class="loading">正在加载答题记录…</p>

      <template v-else>
        <div class="tiles">
          <div class="tile">
            <span class="tk">今日答题</span>
            <span class="tv">{{ todayTotal }}<small>题</small></span>
          </div>
          <div class="tile">
            <span class="tk">累计答题</span>
            <span class="tv">{{ totalAnswers }}<small>题</small></span>
          </div>
          <div class="tile">
            <span class="tk">累计正确率</span>
            <span class="tv">{{ overallPct }}<small>%</small></span>
          </div>
        </div>

        <p class="tiny">
          近 {{ ANALYSIS_DAYS }} 天每天答了多少题——数据来自答题时间戳，没有额外埋点。
        </p>

        <div class="days">
          <div
            v-for="day in recent"
            :key="day.day"
            class="daycol"
            :title="`${day.day} · ${day.total} 题`"
          >
            <span class="dayv">{{ day.total > 0 ? day.total : '' }}</span>
            <div class="daytrack"><i :style="{ height: barHeight(day.total) }"></i></div>
            <span class="dayl">{{ shortDay(day.day) }}</span>
          </div>
        </div>

        <p v-if="totalAnswers === 0" class="dim">还没有答题记录，柱状图会随着练习长出来。</p>
        <p v-else-if="recent.every((day) => day.total === 0)" class="dim">
          最近 {{ ANALYSIS_DAYS }} 天没有练习，累计的 {{ totalAnswers }} 题都在更早的日子。
        </p>
      </template>
    </div>

    <!-- 知识图谱：窄屏时整块横向滚动，宁可滑一下也不把节点字缩成看不清 -->
    <div v-else class="graph-panel">
      <p v-if="graphError || progressError" class="error">{{ graphError || progressError }}</p>
      <p v-else-if="!graph || !progress" class="loading">正在加载知识图谱…</p>

      <template v-else-if="layout">
        <p class="tiny">
          箭头是学习方向：先修知识点在左，掌握后才解锁右边。三色分别是已掌握、
          在学（先修已满足、还没练到达标）、未解锁（先修还没达标）。当前在学：
          <b>{{ progress.knowledge_point.name }}</b>
        </p>

        <svg
          class="graph"
          :viewBox="`0 0 ${layout.width} ${layout.height}`"
          role="img"
          :aria-label="graphLabel"
        >
          <defs>
            <marker
              id="kg-arrow"
              viewBox="0 0 8 8"
              refX="8"
              refY="4"
              markerWidth="8"
              markerHeight="8"
              orient="auto-start-reverse"
            >
              <path d="M0 0 L8 4 L0 8 Z" fill="var(--text3)" />
            </marker>
          </defs>

          <line
            v-for="edge in layout.edges"
            :key="`${edge.source}->${edge.target}`"
            class="edge"
            :class="{ dim: stateOf(edge.target) === 'locked' }"
            :x1="edge.x1"
            :y1="edge.y1"
            :x2="edge.x2"
            :y2="edge.y2"
            marker-end="url(#kg-arrow)"
          />

          <g v-for="node in layout.nodes" :key="node.id">
            <rect
              v-if="node.id === currentId"
              class="ring"
              :x="node.x - 3"
              :y="node.y - 3"
              :width="NODE_W + 6"
              :height="NODE_H + 6"
              rx="8"
            />
            <rect
              class="node"
              :class="[stateOf(node.id), { current: node.id === currentId }]"
              :x="node.x"
              :y="node.y"
              :width="NODE_W"
              :height="NODE_H"
              rx="6"
            />
            <text
              class="node-label"
              :class="stateOf(node.id)"
              :x="node.x + NODE_W / 2"
              :y="node.y + NODE_H / 2 + 4"
              text-anchor="middle"
            >
              {{ node.name }}
            </text>
            <text
              v-if="node.id === currentId"
              class="current-tag"
              :x="node.x + NODE_W / 2"
              :y="node.y - 8"
              text-anchor="middle"
            >
              当前
            </text>
            <title>{{ nodeTitle(node.name, node.id) }}</title>
          </g>
        </svg>

        <!-- 图例从 STATE_LABELS 长出来：三态的文案只有一处定义，改词不会漏掉图例。 -->
        <div class="legend">
          <span v-for="(label, state) in STATE_LABELS" :key="state" class="lg">
            <i class="sw" :class="state"></i>{{ label }} {{ stateCounts[state] }}
          </span>
          <span class="lg"><i class="sw ring-sw"></i>当前知识点</span>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.viewbar {
  display: flex;
  gap: 0.375rem;
  border-bottom: 1px solid var(--line);
  margin-bottom: 1rem;
  flex-wrap: wrap;
}

.viewbar button {
  border: none;
  background: none;
  padding: 0.5rem 0.75rem;
  font-size: var(--meta2);
  cursor: pointer;
  color: var(--text2);
  border-bottom: 2px solid transparent;
  min-height: 2.75rem;
}

.viewbar button.on { color: var(--text); font-weight: 600; border-bottom-color: var(--text); }

.subbar { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 0.75rem; }

.barrow {
  display: flex;
  gap: 0.75rem;
  align-items: center;
  margin: 0.5rem 0;
  font-size: var(--meta2);
  min-height: 2.75rem;
}

.barrow .bl { width: 9.375rem; flex: none; color: var(--text2); }
.barrow .bv { width: 2.75rem; text-align: right; font-variant-numeric: tabular-nums; color: var(--text2); }
.barrow .bn { width: 4.5rem; text-align: right; font-size: var(--meta); color: var(--text3); font-variant-numeric: tabular-nums; }
.barrow.learning .bl { color: var(--text); font-weight: 600; }
.barrow .bar.empty { visibility: hidden; }

/* —— 折线图 —— */
.chart { width: 100%; height: auto; display: block; margin: 0.5rem 0 0.25rem; }
.grid line { stroke: var(--line); stroke-width: 1; }
.grid text { font-size: 0.6875rem; fill: var(--text3); font-variant-numeric: tabular-nums; }
.threshold { stroke: var(--text3); stroke-width: 1; stroke-dasharray: 4 3; }
.trend-line { fill: none; stroke: var(--blue); stroke-width: 2; stroke-linejoin: round; }
.trend-dot { fill: var(--bg); stroke: var(--blue); stroke-width: 2; }
.axis-label { font-size: 0.6875rem; fill: var(--text3); font-variant-numeric: tabular-nums; }

/* —— 题量分布：每天一列，柱高归一 —— */
.tiles { display: flex; gap: 0.625rem; flex-wrap: wrap; margin-bottom: 0.5rem; }
.tile {
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  padding: 0.625rem 0.875rem;
  min-width: 9rem;
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
}
.tile .tk { font-size: var(--meta); color: var(--text3); }
.tile .tv { font-size: 1.5rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.tile .tv small { font-size: var(--meta); font-weight: 400; color: var(--text2); margin-left: 0.25rem; }

/* 列数跟着数据走（grid-auto-flow: column），不把 ANALYSIS_DAYS 抄进 CSS。 */
.days {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(0, 1fr);
  gap: 0.25rem;
  align-items: end;
  margin: 0.75rem 0 0.25rem;
}

.daycol { display: flex; flex-direction: column; align-items: center; gap: 0.25rem; min-width: 0; }
.dayv { font-size: var(--meta); color: var(--text2); font-variant-numeric: tabular-nums; height: 1rem; }
.daytrack {
  width: 100%;
  /* 列宽会随容器变，但柱子本身不该长成方块：14 天挤在一起时留点缝更像分布图。 */
  max-width: 1.75rem;
  height: 7rem;
  background: var(--hover);
  border-radius: 0.1875rem;
  display: flex;
  align-items: flex-end;
  overflow: hidden;
}
.daytrack i { display: block; width: 100%; background: var(--blue); border-radius: 0.1875rem; transition: height 0.2s; }
.dayl { font-size: 0.6875rem; color: var(--text3); font-variant-numeric: tabular-nums; white-space: nowrap; }

/* —— 知识图谱 —— */
.graph-panel { overflow-x: auto; }
.graph { width: 100%; height: auto; display: block; margin: 0.5rem 0; }
.edge { stroke: var(--text3); stroke-width: 1; opacity: 0.55; }
.edge.dim { opacity: 0.2; }
.node { stroke-width: 1; }
.node.mastered { fill: var(--ok-bg); stroke: var(--ok-t); }
.node.learning { fill: var(--tip-bg); stroke: var(--tip-t); }
.node.locked { fill: var(--bg); stroke: var(--line); }
.node.current { stroke-width: 2.5; }
.ring { fill: none; stroke: var(--text2); stroke-width: 1; stroke-dasharray: 3 3; }
.node-label { font-size: 0.6875rem; }
.node-label.mastered { fill: var(--ok-t); }
.node-label.learning { fill: var(--tip-t); }
.node-label.locked { fill: var(--text3); }
.current-tag { font-size: 0.6875rem; fill: var(--text2); font-weight: 600; }

.legend { display: flex; gap: 1rem; flex-wrap: wrap; font-size: var(--meta); color: var(--text2); }
.lg { display: inline-flex; align-items: center; gap: 0.375rem; }
.sw { width: 0.75rem; height: 0.75rem; border-radius: 0.1875rem; display: inline-block; border: 1px solid transparent; }
.sw.mastered { background: var(--ok-bg); border-color: var(--ok-t); }
.sw.learning { background: var(--tip-bg); border-color: var(--tip-t); }
.sw.locked { background: var(--bg); border-color: var(--line); }
.sw.ring-sw { border: 1px dashed var(--text2); border-radius: 0.25rem; }

@media (max-width: 768px) {
  /* 窄屏换行成两排：一行 14 根柱子会挤成线。 */
  .days { grid-auto-flow: row; grid-template-columns: repeat(7, 1fr); }
  .barrow .bl { width: 6.5rem; }
  /* 图谱按原尺寸横向滚动：缩到 390px 宽时节点文字只剩 4px，不如让学习者滑一下。 */
  .graph { min-width: 44rem; }
}
</style>
