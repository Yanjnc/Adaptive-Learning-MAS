<script setup lang="ts">
/**
 * 指导者端系统组「变式题审核」（#8 A）。
 *
 * 三块内容：统计条（总数 / 待审核 / 已通过 / 已屏蔽 + llm 与备用题占比）、
 * 筛选（状态、来源）与一页变式题。「通过 / 屏蔽」只改那道题的审核状态，
 * 可以改主意；被屏蔽的题不再出给学习者，待审核的题照常出（否则新库无题可做）。
 *
 * 页面只呈现后端下发的审核态，不自己推断「该不该出」——出题规则在协调者那里。
 */
import { computed, onMounted, ref } from 'vue'

import { ApiError } from '../../http'
import {
  loadQuestionStats,
  loadQuestions,
  reviewQuestion,
  type QuestionSource,
  type QuestionStats,
  type ReviewStatus,
  type ReviewedQuestion,
} from '../../review'
import { formatStamp } from '../../time'

const PAGE_SIZE = 10

const questions = ref<ReviewedQuestion[]>([])
const total = ref(0)
const stats = ref<QuestionStats | null>(null)
const statusFilter = ref<ReviewStatus | ''>('')
const sourceFilter = ref<QuestionSource | ''>('')
const offset = ref(0)
const busy = ref(false)
const error = ref('')

const pageNumber = computed(() => Math.floor(offset.value / PAGE_SIZE) + 1)
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))

const DIFFICULTY_LABELS: Record<string, string> = { low: '低', medium: '中', high: '高' }

function difficultyLabel(value: string): string {
  return DIFFICULTY_LABELS[value] ?? value
}

const STATUS_LABELS: Record<ReviewStatus, string> = {
  pending: '待审核',
  approved: '已通过',
  blocked: '已屏蔽',
}

function statusLabel(value: ReviewStatus): string {
  return STATUS_LABELS[value] ?? value
}

/** 语义色只借 ok/warn/bad 三个类名：已通过绿、待审核黄、已屏蔽红。 */
function statusKind(value: ReviewStatus): string {
  if (value === 'approved') return 'ok'
  if (value === 'pending') return 'warn'
  return 'bad'
}

const SOURCE_LABELS: Record<QuestionSource, string> = {
  llm: 'LLM 生成',
  fallback: '备用题',
}

function sourceLabel(value: QuestionSource): string {
  return SOURCE_LABELS[value] ?? value
}

function ratioText(ratio: number): string {
  return `${Math.round(ratio * 100)}%`
}

/** 统计条上的几个数；还没取到统计时整条不显示，免得先闪一组 0。 */
const statusCounts = computed(() => stats.value?.by_status ?? null)

async function run(action: () => Promise<unknown>): Promise<void> {
  error.value = ''
  busy.value = true
  try {
    await action()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : '网络异常，请稍后再试'
  } finally {
    busy.value = false
  }
}

/** 取当前页与统计；审核改变状态后也走这里，图片段与数字始终同一时刻。 */
async function refresh(): Promise<void> {
  const [page, summary] = await Promise.all([
    loadQuestions({
      status: statusFilter.value,
      source: sourceFilter.value,
      limit: PAGE_SIZE,
      offset: offset.value,
    }),
    loadQuestionStats(),
  ])
  questions.value = page.items
  total.value = page.total
  stats.value = summary
  // 筛选后最后一条被移走时当前页会空掉：退一页，别让指导者对着空白页发呆。
  if (questions.value.length === 0 && offset.value > 0) {
    offset.value = Math.max(0, offset.value - PAGE_SIZE)
    const fallbackPage = await loadQuestions({
      status: statusFilter.value,
      source: sourceFilter.value,
      limit: PAGE_SIZE,
      offset: offset.value,
    })
    questions.value = fallbackPage.items
    total.value = fallbackPage.total
  }
}

function changeFilters(): void {
  offset.value = 0
  void run(refresh)
}

function go(delta: number): void {
  offset.value = Math.max(0, offset.value + delta * PAGE_SIZE)
  void run(refresh)
}

/** 通过 / 屏蔽（可改口）：只动这一道题，随后刷新当前页与统计条。 */
function decide(question: ReviewedQuestion, status: 'approved' | 'blocked'): void {
  void run(async () => {
    await reviewQuestion(question.question_id, status)
    await refresh()
  })
}

onMounted(() => {
  void run(refresh)
})
</script>

<template>
  <section>
    <div class="page-title">变式题审核</div>
    <div class="page-sub">
      审核已生成的变式题：通过或屏蔽；被屏蔽的题不再出给学习者，待审核的题照常出。
    </div>

    <div v-if="error" class="callout bad">
      <span class="ci">❌</span><div>{{ error }}</div>
    </div>

    <div v-if="stats && statusCounts" class="stats">
      <div class="stat">
        <span class="stat-label">总题数</span>
        <b class="stat-value">{{ stats.total }}</b>
      </div>
      <div class="stat">
        <span class="stat-label">待审核</span>
        <b class="stat-value">{{ statusCounts.pending }}</b>
      </div>
      <div class="stat">
        <span class="stat-label">已通过</span>
        <b class="stat-value ok-text">{{ statusCounts.approved }}</b>
      </div>
      <div class="stat">
        <span class="stat-label">已屏蔽</span>
        <b class="stat-value bad-text">{{ statusCounts.blocked }}</b>
      </div>
      <div class="stat wide">
        <span class="stat-label">来源占比（LLM 生成 / 备用题）</span>
        <b class="stat-value">
          {{ ratioText(stats.source_ratio.llm) }} / {{ ratioText(stats.source_ratio.fallback) }}
        </b>
        <span class="tiny">
          共 {{ stats.by_source.llm }} 道 LLM 题、{{ stats.by_source.fallback }} 道备用题
        </span>
      </div>
    </div>

    <div class="blk">
      <header>🔎 筛选</header>
      <div class="blk-body row">
        <label class="filter">
          <span>审核状态</span>
          <select v-model="statusFilter" class="inp" :disabled="busy" @change="changeFilters">
            <option value="">全部</option>
            <option value="pending">待审核</option>
            <option value="approved">已通过</option>
            <option value="blocked">已屏蔽</option>
          </select>
        </label>
        <label class="filter">
          <span>来源</span>
          <select v-model="sourceFilter" class="inp" :disabled="busy" @change="changeFilters">
            <option value="">全部</option>
            <option value="llm">LLM 生成</option>
            <option value="fallback">备用题</option>
          </select>
        </label>
        <span class="tiny">共 {{ total }} 道符合条件</span>
      </div>
    </div>

    <div class="blk">
      <header>📝 变式题</header>
      <div class="blk-body">
        <p v-if="questions.length === 0" class="dim">
          还没有符合条件的变式题。孩子练几道题后，这里会出现待审核的题目。
        </p>
        <div v-for="question in questions" :key="question.question_id" class="q-row">
          <div class="q-head">
            <span class="q-stem">{{ question.stem }}</span>
            <span class="tag" :class="statusKind(question.review_status)">
              {{ statusLabel(question.review_status) }}
            </span>
            <span class="tag" :class="question.source === 'fallback' ? 'warn' : ''">
              {{ sourceLabel(question.source) }}
            </span>
          </div>
          <div class="q-meta">
            <span>{{ question.knowledge_point_name }}</span>
            <span>难度：{{ difficultyLabel(question.difficulty) }}</span>
            <span>答案：{{ question.answer }}</span>
            <span v-if="question.reviewed_at !== null" class="tiny">
              上次审核：{{ formatStamp(question.reviewed_at) }}
            </span>
          </div>
          <div class="row">
            <button
              class="btn"
              type="button"
              :disabled="busy || question.review_status === 'approved'"
              @click="decide(question, 'approved')"
            >
              {{ question.review_status === 'approved' ? '已通过' : '通过' }}
            </button>
            <button
              class="btn danger"
              type="button"
              :disabled="busy || question.review_status === 'blocked'"
              @click="decide(question, 'blocked')"
            >
              {{ question.review_status === 'blocked' ? '已屏蔽' : '屏蔽' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <div class="row pager">
      <button class="btn ghost" type="button" :disabled="busy || offset === 0" @click="go(-1)">
        上一页
      </button>
      <span class="tiny">第 {{ pageNumber }} / {{ totalPages }} 页</span>
      <button
        class="btn ghost"
        type="button"
        :disabled="busy || pageNumber >= totalPages"
        @click="go(1)"
      >
        下一页
      </button>
    </div>
  </section>
</template>

<style scoped>
.stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(8.5rem, 1fr));
  gap: 0.5rem;
  margin: 0.75rem 0;
}
.stat {
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  padding: 0.625rem 0.75rem;
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
  background: var(--panel);
}
.stat.wide { grid-column: span 2; }
.stat-label { font-size: var(--meta); color: var(--text3); }
.stat-value { font-size: 1.375rem; }
.ok-text { color: var(--ok-t); }
.bad-text { color: var(--bad-t); }

.filter { display: flex; align-items: center; gap: 0.375rem; font-size: var(--meta2); }

.q-row { padding: 0.625rem 0; }
.q-row + .q-row { border-top: 1px solid var(--line); }
.q-head { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: baseline; }
.q-stem { font-size: var(--kid); font-weight: 600; }
.q-meta { display: flex; flex-wrap: wrap; gap: 0.375rem 0.75rem; margin: 0.25rem 0 0.5rem; font-size: var(--meta2); color: var(--text2); }
.pager { margin-top: 0.5rem; }
</style>
