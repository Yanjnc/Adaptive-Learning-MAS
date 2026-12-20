<script setup lang="ts">
/**
 * 指导者端「评委区」（#13 D3）：agent 轨迹时间线 + 掌握度口径，导师评审时只读。
 *
 * 两条原则写在这里，改页面时别丢：
 * 1. **零拼装**——每行轨迹、每个掌握度数字都照后端下发原样显示。`output_summary`
 *    由后端生成，界面不摘要也不补全；degraded 没有原因就直接说「缺失」，那是
 *    契约违例，藏起来等于替后端圆谎。
 * 2. **不把先验当成绩**——`sample_sufficient=false` 时掌握度只是一条中性先验，
 *    界面只说「样本不足」，不画进度条，也不把 prior 显示成正确率。
 * 3. **算法口径以后端为准**——说明与参数取自 `progress.mastery_model`，不写死
 *    滑动窗口；ELO 下显示能力评分与遗忘曲线保持率。
 *
 * 字号：本页是新增的评委端界面，最小 16px（`--meta`/`--meta2` 那套 12/14px 是
 * 学习者端元信息层，这里一概不用）。所以本页不套 `.blk`/`.tiny`/`.tag` 那些带
 * 学习者端字号的全局块，自己写一套 1rem 起步的样式。
 */
import { computed, onMounted, ref, watch } from 'vue'

import {
  fetchKnowledgeGraph,
  masteryModelDescription,
  masteryPercent,
  type KnowledgeGraph,
  type Progress,
} from '../../api'
import { fetchGuideProgress, type BoundLearner } from '../../auth'
import { learnerNameOf, loadAgentTraces, type AgentTrace } from '../../guide'
import { ApiError } from '../../http'
import { formatStamp } from '../../time'

const props = defineProps<{ learners: BoundLearner[] }>()

const nameOf = computed(() => learnerNameOf(props.learners))

/** 空串 = 全部学习者（总览）：总览只有时间线，掌握度要指定是哪位。 */
const learnerId = ref('')

const traces = ref<AgentTrace[] | null>(null)
const traceError = ref('')
const traceLoading = ref(false)

const progress = ref<Progress | null>(null)
const progressError = ref('')
const progressLoading = ref(false)

/** 当前掌握度算法说明：取自进度响应的 mastery_model。 */
const modelDescription = computed(() =>
  progress.value === null ? '' : masteryModelDescription(progress.value.mastery_model),
)

/** 轨迹里只有知识点 ID；名称从公开的知识图谱端点换，取不到就退回显示 ID。 */
const graph = ref<KnowledgeGraph | null>(null)

const busy = computed(() => traceLoading.value || progressLoading.value)

const pointNames = computed(
  () => new Map((graph.value?.knowledge_points ?? []).map((point) => [point.id, point.name])),
)

function pointName(id: string): string {
  return pointNames.value.get(id) ?? id
}

const DIFFICULTY_LABELS: Record<string, string> = { low: '低', medium: '中', high: '高' }

function difficultyLabel(value: string): string {
  return DIFFICULTY_LABELS[value] ?? value
}

const AGENT_LABELS: Record<string, string> = { question_gen: '出题', tutor: '答疑' }

function agentLabel(value: string): string {
  return AGENT_LABELS[value] ?? value
}

const OUTCOME_LABELS: Record<string, string> = { ok: '成功', degraded: '降级', failed: '失败' }

function outcomeLabel(value: string): string {
  return OUTCOME_LABELS[value] ?? value
}

/** 语义色只借 ok/warn/bad 三个类名，样式在本页重写，不继承学习者端字号。 */
function outcomeKind(value: string): string {
  if (value === 'ok') return 'ok'
  if (value === 'degraded') return 'warn'
  return 'bad'
}

async function loadGraph(): Promise<void> {
  try {
    graph.value = await fetchKnowledgeGraph()
  } catch {
    // 图谱只用来把 ID 换成名称：取不到就少一层可读性，不能让整页空着。
    graph.value = null
  }
}

async function loadTraces(): Promise<void> {
  traceLoading.value = true
  traceError.value = ''
  try {
    traces.value = await loadAgentTraces(learnerId.value === '' ? null : learnerId.value)
  } catch (caught) {
    traceError.value = caught instanceof ApiError ? caught.message : '网络异常，请稍后再试'
  } finally {
    traceLoading.value = false
  }
}

async function loadProgress(): Promise<void> {
  if (learnerId.value === '') {
    progress.value = null
    progressError.value = ''
    return
  }
  progressLoading.value = true
  progressError.value = ''
  try {
    progress.value = await fetchGuideProgress(learnerId.value)
  } catch (caught) {
    progress.value = null
    progressError.value = caught instanceof ApiError ? caught.message : '网络异常，请稍后再试'
  } finally {
    progressLoading.value = false
  }
}

/** 换学习者：时间线跟着按 learner_id 过滤，掌握度面板只在选定某一位时出现。 */
async function refresh(): Promise<void> {
  await Promise.all([loadTraces(), loadProgress()])
}

watch(learnerId, () => {
  // 先清空上一位的数据：否则新名字下会短暂挂着上一位的轨迹与掌握度，评审看到的是错人。
  traces.value = null
  progress.value = null
  void refresh()
})

onMounted(() => {
  void loadGraph()
  void loadTraces()
})
</script>

<template>
  <section class="judge">
    <div class="page-title">评委区</div>
    <div class="sub">
      agent 轨迹与掌握度口径的只读视图：数据照后端下发展示，界面不摘要、不补全。
    </div>

    <div class="toolbar">
      <label class="picker">
        <span>学习者</span>
        <select v-model="learnerId" class="select">
          <option value="">全部学习者（总览）</option>
          <option v-for="entry in learners" :key="entry.learner_id" :value="entry.learner_id">
            {{ entry.username }}
          </option>
        </select>
      </label>
      <button class="btn ghost" type="button" :disabled="busy" @click="refresh">刷新</button>
      <span class="hint">时间线最多 50 行，新行在前。</span>
    </div>

    <div class="card">
      <div class="card-head">
        <b>🛰 agent 轨迹</b>
        <span v-if="traces !== null" class="count">{{ traces.length }} 行</span>
      </div>
      <div class="card-body">
        <p v-if="traceLoading && traces === null" class="dim">正在加载轨迹…</p>
        <div v-else-if="traceError !== ''" class="fail">
          <p>{{ traceError }}</p>
          <button class="btn ghost" type="button" @click="loadTraces">重试</button>
        </div>
        <p v-else-if="traces !== null && traces.length === 0" class="dim">
          还没有轨迹行。先去练习页答一道题，再回来点「刷新」。
        </p>
        <p v-else-if="traces === null" class="dim">正在加载轨迹…</p>
        <ol v-else class="traces">
          <li
            v-for="(trace, index) in traces"
            :key="trace.id"
            class="trace"
            :class="{ latest: index === 0 }"
          >
            <div class="trace-top">
              <span v-if="index === 0" class="badge newest">最新</span>
              <span class="stamp">{{ formatStamp(trace.ts) }}</span>
              <span class="badge">{{ agentLabel(trace.agent) }}</span>
              <span class="badge" :class="outcomeKind(trace.outcome)">
                {{ outcomeLabel(trace.outcome) }}
              </span>
              <span class="dim">{{ nameOf(trace.learner_id) }}</span>
            </div>

            <dl class="fields">
              <div><dt>agent</dt><dd class="mono">{{ trace.agent }}</dd></div>
              <div><dt>question_id</dt><dd class="mono">{{ trace.question_id }}</dd></div>
              <div>
                <dt>知识点</dt>
                <dd>{{ pointName(trace.knowledge_point) }}<span class="mono dim">（{{ trace.knowledge_point }}）</span></dd>
              </div>
              <div><dt>档位</dt><dd>{{ difficultyLabel(trace.difficulty) }}</dd></div>
              <div><dt>attempt</dt><dd>{{ trace.attempt }}（第 {{ trace.attempt + 1 }} 次尝试）</dd></div>
              <div><dt>outcome</dt><dd class="mono">{{ trace.outcome }}</dd></div>
              <div><dt>provider</dt><dd class="mono">{{ trace.provider }}</dd></div>
              <div><dt>latency_ms</dt><dd>{{ trace.latency_ms }} ms</dd></div>
              <div><dt>input_kind</dt><dd class="mono">{{ trace.input_kind }}</dd></div>
            </dl>

            <p v-if="trace.outcome === 'degraded'" class="degraded">
              降级原因：{{ trace.degraded_reason ?? '（后端没给，违反 trace v0 契约）' }}
            </p>
            <p class="summary">{{ trace.output_summary }}</p>
          </li>
        </ol>
      </div>
    </div>

    <div v-if="learnerId !== ''" class="card">
      <div class="card-head">
        <b>📊 掌握度口径</b>
        <span class="count">{{ nameOf(learnerId) }}</span>
      </div>
      <div class="card-body">
        <p v-if="progressLoading && progress === null" class="dim">正在加载掌握度…</p>
        <div v-else-if="progressError !== ''" class="fail">
          <p>{{ progressError }}</p>
          <button class="btn ghost" type="button" @click="loadProgress">重试</button>
        </div>
        <template v-else-if="progress !== null">
          <p class="sub">{{ modelDescription }}</p>
          <div v-for="entry in progress.mastery" :key="entry.knowledge_point.id" class="mastery">
            <div class="mastery-top">
              <b>{{ entry.knowledge_point.name }}</b>
              <span class="rule">
                <template v-if="entry.window_size !== null">
                  {{ entry.window_size }} 题滑动窗口估计，阈值 {{ entry.threshold }}（{{ masteryPercent(entry.threshold) }}%）
                </template>
                <template v-else>
                  <template v-if="entry.rating !== null">ELO 能力评分 {{ entry.rating.toFixed(1) }} · </template>
                  <template v-if="entry.retention !== null">保持率 {{ masteryPercent(entry.retention) }}% · </template>
                  阈值 {{ entry.threshold }}（{{ masteryPercent(entry.threshold) }}%）
                </template>
              </span>
            </div>

            <div class="mastery-value">
              <template v-if="entry.mastery === null">
                <span class="dim">还没练过这个点，没有估计。</span>
              </template>
              <template v-else-if="entry.sample_sufficient">
                <span class="num">{{ masteryPercent(entry.mastery) }}%</span>
                <div class="bar">
                  <i :style="{ width: `${masteryPercent(entry.mastery)}%` }"></i>
                  <span class="mark" :style="{ left: `${entry.threshold * 100}%` }"></span>
                </div>
              </template>
              <template v-else>
                <span class="insufficient">样本不足</span>
                <span class="dim">
                  （<template v-if="entry.window_size !== null">窗口内已答 {{ entry.recent_attempts.length }} 题，未满 {{ entry.window_size }} 题；</template>
                  起步先验 {{ masteryPercent(entry.prior) }}% 不计为成绩）
                </span>
              </template>
            </div>

            <p v-if="entry.recent_attempts.length === 0" class="dim">还没有作答记录。</p>
            <ol v-else class="attempts">
              <li v-for="attempt in entry.recent_attempts" :key="`${attempt.question_id}-${attempt.ts}`">
                <span class="badge" :class="attempt.correct ? 'ok' : 'bad'">
                  {{ attempt.correct ? '对' : '错' }}
                </span>
                <span class="mono">{{ attempt.question_id }}</span>
                <span class="dim">{{ formatStamp(attempt.ts) }}</span>
              </li>
            </ol>
          </div>
        </template>
        <p v-else class="dim">正在加载掌握度…</p>
      </div>
    </div>

    <p v-else class="sub gap">选一位学习者，就能并排看他的轨迹与掌握度口径。</p>
  </section>
</template>

<style scoped>
/* 评委端最小字号 16px：本页全部文字从这里起步，元信息也不再降级（含等宽 ID）。 */
.judge { font-size: 1rem; line-height: 1.6; }

.sub { color: var(--text2); margin: 0 0 0.75rem; }
.gap { margin-top: 0.75rem; }

.toolbar { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 0.75rem; }
.picker { display: flex; align-items: center; gap: 0.5rem; }
.select {
  border: 1px solid var(--line);
  border-radius: var(--r);
  padding: 0.5rem 0.75rem;
  font-size: 1rem;
  min-height: 2.75rem;
  background: var(--panel);
  color: var(--text);
}
.hint { color: var(--text3); }

.card { border: 1px solid var(--line); border-radius: var(--r-lg); background: var(--panel); margin: 0.75rem 0; }
.card-head {
  display: flex; align-items: center; gap: 0.625rem;
  padding: 0.625rem 0.875rem; border-bottom: 1px solid var(--line); font-size: 1rem;
}
.card-body { padding: 0.75rem 0.875rem; }
.count { color: var(--text3); }
.dim { color: var(--text3); }
.mono { font-family: ui-monospace, monospace; font-size: 1rem; }

.fail { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; color: var(--bad-t); }
.fail p { margin: 0; }

.badge {
  display: inline-block; border: 1px solid var(--line); border-radius: 0.1875rem;
  padding: 0.0625rem 0.5rem; font-size: 1rem; color: var(--text2); white-space: nowrap;
}
.badge.ok { background: var(--ok-bg); color: var(--ok-t); border-color: transparent; }
.badge.bad { background: var(--bad-bg); color: var(--bad-t); border-color: transparent; }
.badge.warn { background: var(--tip-bg); color: var(--tip-t); border-color: transparent; }
.badge.newest { background: var(--blue); border-color: transparent; color: var(--on-primary); font-weight: 600; }

.traces { list-style: none; margin: 0; padding: 0; }
.trace {
  border: 1px solid var(--line); border-left: 3px solid var(--line);
  border-radius: var(--r); padding: 0.625rem 0.75rem; margin: 0 0 0.625rem;
}
/* 最新一行：评审视线先落在这里（「答题后时间线出现新行」）。 */
.trace.latest { border-left-color: var(--blue); background: var(--trace-latest-bg); }
.trace-top { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.375rem; }
.stamp { font-family: ui-monospace, monospace; font-size: 1rem; font-weight: 600; }

.fields {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr));
  gap: 0.125rem 1.25rem; margin: 0 0 0.375rem;
}
.fields > div { display: flex; gap: 0.5rem; align-items: baseline; }
.fields dt { color: var(--text3); min-width: 6rem; flex: none; }
.fields dd { margin: 0; word-break: break-all; }

.degraded {
  margin: 0.25rem 0; padding: 0.375rem 0.625rem; border-radius: var(--r);
  background: var(--tip-bg); color: var(--tip-t);
}
.summary { margin: 0.375rem 0 0; color: var(--text); }

.mastery { border-top: 1px solid var(--line); padding: 0.625rem 0; }
.mastery:first-of-type { border-top: none; }
.mastery-top { display: flex; justify-content: space-between; gap: 1rem; flex-wrap: wrap; }
.rule { color: var(--text2); }
.mastery-value { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-top: 0.25rem; }
.num { font-weight: 700; font-size: 1.125rem; }
.insufficient { font-weight: 600; color: var(--text2); }

.attempts { list-style: none; margin: 0.375rem 0 0; padding: 0; }
.attempts li { display: flex; align-items: center; gap: 0.625rem; padding: 0.1875rem 0; }

@media (max-width: 768px) {
  .fields { grid-template-columns: 1fr; }
}
</style>
