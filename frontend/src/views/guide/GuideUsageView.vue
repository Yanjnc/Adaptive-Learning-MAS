<script setup lang="ts">
/**
 * Token 统计页（#8 C）：总量块 + 按 agent 横条 + 按日柱条，纯 CSS，无图表库。
 *
 * 三块聚合全是后端算好的（`GET /guide/token-stats`）：这里只回答「条多宽」与
 * 「叫什么名字」。横条按本组最大值归一，所以比的是 agent 之间的相对量级；
 * 柱条同理按当天最大值归一，日期多时（30/90 天）柱下只标首末两天，其余靠悬停。
 */
import { computed, onMounted, ref } from 'vue'

import { ApiError } from '../../http'
import {
  USAGE_DAY_OPTIONS,
  agentLabel,
  barPercent,
  dayLabel,
  formatNumber,
  loadTokenStats,
  sharePercent,
  shortDate,
  type TokenStats,
  type TokenTotals,
  type UsageDays,
} from '../../usage'

const EMPTY_TOTALS: TokenTotals = {
  calls: 0,
  failed: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  total_tokens: 0,
}

const days = ref<UsageDays>(30)
const stats = ref<TokenStats | null>(null)
const error = ref('')
const busy = ref(false)

const totals = computed<TokenTotals>(() => stats.value?.totals ?? EMPTY_TOTALS)
const agents = computed(() => stats.value?.by_agent ?? [])
const dayRows = computed(() => stats.value?.by_day ?? [])
const hasCalls = computed(() => totals.value.calls > 0)
const agentMax = computed(() => Math.max(0, ...agents.value.map((entry) => entry.total_tokens)))
const dayMax = computed(() => Math.max(0, ...dayRows.value.map((entry) => entry.total_tokens)))
/** 7 天窗口每根柱子下面标日期都放得下；30/90 天只标首末，否则糊成一片。 */
const labelEveryDay = computed(() => dayRows.value.length <= 7)

function agentTagKind(entry: { failed: number }): string {
  return entry.failed > 0 ? 'bad' : ''
}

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

/** 切窗口后快速再切：晚到的旧响应丢掉，别让 90 天的数字盖住刚选的 7 天。 */
async function refresh(): Promise<void> {
  const requested = days.value
  await run(async () => {
    const loaded = await loadTokenStats(requested)
    if (requested !== days.value) return
    stats.value = loaded
  })
}

function switchDays(option: UsageDays): void {
  if (option === days.value) return
  days.value = option
  void refresh()
}

onMounted(() => {
  void refresh()
})
</script>

<template>
  <section>
    <div class="page-title">Token 统计</div>
    <div class="page-sub">
      每次 LLM 调用落一行，按智能体与 UTC 日期拆分。失败调用也计数——有调用、没拿到结果，同样是花了钱。
    </div>

    <div v-if="error" class="callout bad">
      <span class="ci">❌</span><div>{{ error }}</div>
    </div>

    <div class="toolbar">
      <div class="seg">
        <button
          v-for="option in USAGE_DAY_OPTIONS"
          :key="option"
          type="button"
          :class="{ on: days === option }"
          :disabled="busy"
          @click="switchDays(option)"
        >
          近 {{ option }} 天
        </button>
      </div>
      <span v-if="stats" class="tiny dim">
        区间内共 {{ formatNumber(totals.calls) }} 次调用，{{ formatNumber(totals.failed) }} 次失败
      </span>
    </div>

    <div v-if="busy && stats === null" class="callout tip">
      <span class="ci">⏳</span><div>正在汇总调用记录…</div>
    </div>

    <template v-else-if="stats">
      <div class="cards">
        <div class="stat">
          <b>{{ formatNumber(totals.calls) }}</b>
          <span>调用次数</span>
        </div>
        <div class="stat" :class="{ alarm: totals.failed > 0 }">
          <b>{{ formatNumber(totals.failed) }}</b>
          <span>失败次数</span>
        </div>
        <div class="stat">
          <b>{{ formatNumber(totals.prompt_tokens) }}</b>
          <span>prompt tokens</span>
        </div>
        <div class="stat">
          <b>{{ formatNumber(totals.completion_tokens) }}</b>
          <span>completion tokens</span>
        </div>
        <div class="stat">
          <b>{{ formatNumber(totals.total_tokens) }}</b>
          <span>total tokens</span>
        </div>
      </div>

      <div v-if="!hasCalls" class="callout tip">
        <span class="ci">💡</span>
        <div>还没有调用记录。孩子取一次题、问一次 Tutor，这里就会有数。</div>
      </div>

      <template v-else>
        <div class="blk">
          <header>🧩 按智能体</header>
          <div class="blk-body">
            <div v-for="entry in agents" :key="entry.agent" class="agent-row">
              <div class="agent-head">
                <b>{{ agentLabel(entry.agent) }}</b>
                <span class="tag" :class="agentTagKind(entry)">{{ entry.failed }} 次失败</span>
                <span class="tiny dim">
                  {{ formatNumber(entry.calls) }} 次调用 ·
                  {{ formatNumber(entry.total_tokens) }} tokens ·
                  占 {{ sharePercent(entry.total_tokens, totals.total_tokens) }}%
                </span>
              </div>
              <div class="hbar">
                <i :style="{ width: `${barPercent(entry.total_tokens, agentMax)}%` }"></i>
              </div>
              <div class="tiny dim">
                prompt {{ formatNumber(entry.prompt_tokens) }} · completion
                {{ formatNumber(entry.completion_tokens) }}
              </div>
            </div>
          </div>
        </div>

        <div class="blk">
          <header>📅 按日</header>
          <div class="blk-body">
            <p class="tiny dim">
              按 UTC 日期分桶；悬停柱条看当天的调用次数与 tokens，没调用的日子是空格子。
            </p>
            <div class="cols">
              <div
                v-for="entry in dayRows"
                :key="entry.date"
                class="col"
                :title="`${dayLabel(entry.date)} · ${entry.calls} 次调用 · ${formatNumber(entry.total_tokens)} tokens`"
              >
                <div class="col-plot">
                  <i :style="{ height: `${barPercent(entry.total_tokens, dayMax)}%` }"></i>
                </div>
                <span v-if="labelEveryDay" class="col-date">{{ shortDate(entry.date) }}</span>
              </div>
            </div>
            <div v-if="!labelEveryDay && dayRows.length > 0" class="col-range">
              <span>{{ dayLabel(dayRows[0]!.date) }}</span>
              <span>{{ dayLabel(dayRows[dayRows.length - 1]!.date) }}</span>
            </div>
          </div>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 0.75rem; margin: 0.5rem 0 0.75rem; }

/* —— 总量块 —— */
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(9rem, 1fr)); gap: 0.5rem; }
.stat {
  border: 1px solid var(--line); border-radius: var(--r); background: var(--panel);
  padding: 0.625rem 0.75rem; display: flex; flex-direction: column; gap: 0.125rem;
}
.stat b { font-size: 1.25rem; font-variant-numeric: tabular-nums; }
.stat span { font-size: var(--meta); color: var(--text3); }
.stat.alarm b { color: var(--bad-t); }

/* —— 按 agent 横条：宽度按本组最大值归一 —— */
.agent-row { padding: 0.5rem 0; }
.agent-row + .agent-row { border-top: 1px solid var(--line); }
.agent-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.375rem 0.625rem; }
.hbar {
  height: 0.5rem; margin: 0.375rem 0; background: var(--line);
  border-radius: 0.25rem; overflow: hidden;
}
.hbar i { display: block; height: 100%; background: var(--blue); border-radius: 0.25rem; }

/* —— 按日柱条：高度按当天最大值归一，底部对齐 —— */
.cols {
  display: flex; align-items: flex-end; gap: 2px; height: 9rem;
  margin-top: 0.5rem; border-bottom: 1px solid var(--line);
}
.col { flex: 1; min-width: 0; height: 100%; display: flex; flex-direction: column; justify-content: flex-end; }
.col:hover { background: var(--hover); }
.col-plot { flex: 1; display: flex; align-items: flex-end; }
.col-plot i { display: block; width: 100%; background: var(--blue); border-radius: 1px 1px 0 0; }
.col-date { font-size: 0.6875rem; color: var(--text3); text-align: center; padding-top: 0.25rem; white-space: nowrap; }
.col-range { display: flex; justify-content: space-between; font-size: var(--meta); color: var(--text3); padding-top: 0.25rem; }
</style>
