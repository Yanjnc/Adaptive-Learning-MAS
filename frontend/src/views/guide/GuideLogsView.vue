<script setup lang="ts">
/**
 * 系统日志页（#8 D）：结构化日志的筛选、表格与分页。
 *
 * 三条原则写在这里，改页面时别丢：
 * 1. **只读**——日志是观测面，页面不写、不改、不删；「刷新」就是再查一次。
 * 2. **零拼装**——摘要照后端下发显示，详情点行展开才看；界面不替后端补原因。
 * 3. **筛选与分页都算后端**——前端只递条件与 offset，`total` 由后端算；
 *    否则翻到底该不该停、筛选后还剩多少，两个地方会各说各话。
 *
 * 全部沿用指导者端现有的 `.blk` / `.callout` / `.tag` 与 `run()` + `busy` + `error`
 * 模式，字号走全局元信息层（本页是指导者端系统组页面，不是评委台）。
 */
import { computed, onMounted, ref } from 'vue'

import { ApiError } from '../../http'
import { loadLogs, type LogPage } from '../../logs'
import { formatStamp } from '../../time'

/** 事件下拉的取值：design.md §3.1 列出的那一套，另加「全部」。 */
const EVENT_OPTIONS: readonly { value: string; label: string }[] = [
  { value: '', label: '全部事件' },
  { value: 'provider_error', label: 'provider 错误' },
  { value: 'question_degraded', label: '出题降级' },
  { value: 'tutor_degraded', label: '答疑降级' },
  { value: 'http_5xx', label: '服务端错误' },
  { value: 'graph_updated', label: '图谱更新' },
  { value: 'corpus_extract', label: '语料提取' },
]

/** 来源下拉：与事件同样是已知取值的封闭集合，未知来源仍可在表格里看到。 */
const SOURCE_OPTIONS: readonly { value: string; label: string }[] = [
  { value: '', label: '全部来源' },
  { value: 'provider', label: 'provider' },
  { value: 'coordinator', label: '协调者' },
  { value: 'tutor', label: 'Tutor' },
  { value: 'http', label: 'HTTP 层' },
  { value: 'corpus', label: '语料' },
  { value: 'review', label: '审核' },
]

const LEVEL_LABELS: Record<string, string> = { info: '信息', warning: '警告', error: '错误' }

/** 每页条数与后端上限（200）无关，是「一屏能看完多少行」的取舍。 */
const PAGE_SIZE = 20

const level = ref('')
const event = ref('')
const source = ref('')
const offset = ref(0)

const page = ref<LogPage | null>(null)
const expandedId = ref<number | null>(null)
const busy = ref(false)
const error = ref('')

const items = computed(() => page.value?.items ?? [])
const total = computed(() => page.value?.total ?? 0)

/** 当前页第一条在全部结果里排第几（1 起）；空页就显示 0。 */
const rangeStart = computed(() => (total.value === 0 ? 0 : offset.value + 1))
const rangeEnd = computed(() => offset.value + items.value.length)
const hasPrev = computed(() => offset.value > 0)
const hasNext = computed(() => offset.value + PAGE_SIZE < total.value)

function levelLabel(value: string): string {
  return LEVEL_LABELS[value] ?? value
}

/** 级别标签借全局 ok / warn / bad 三色：错误最刺眼，信息最轻。 */
function levelKind(value: string): string {
  if (value === 'error') return 'bad'
  if (value === 'warning') return 'warn'
  return 'ok'
}

async function run(action: () => Promise<void>): Promise<void> {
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

async function fetchPage(): Promise<void> {
  page.value = await loadLogs({
    level: level.value,
    event: event.value,
    source: source.value,
    limit: PAGE_SIZE,
    offset: offset.value,
  })
}

/** 换筛选条件回到第一页：停在第 3 页却换了条件，看到的会是「空的第 3 页」。 */
function applyFilters(): void {
  offset.value = 0
  expandedId.value = null
  void run(fetchPage)
}

function prev(): void {
  offset.value = Math.max(0, offset.value - PAGE_SIZE)
  expandedId.value = null
  void run(fetchPage)
}

function next(): void {
  offset.value += PAGE_SIZE
  expandedId.value = null
  void run(fetchPage)
}

/** 点整行展开/收起详情：同一时刻只展开一行，避免长详情把表格顶散。 */
function toggle(id: number): void {
  expandedId.value = expandedId.value === id ? null : id
}

onMounted(() => {
  void run(fetchPage)
})
</script>

<template>
  <section>
    <div class="page-title">系统日志</div>
    <div class="page-sub">
      结构化日志：降级事件、provider 错误与 5xx，可按级别、事件与来源筛选，新的事件在前。
    </div>

    <div v-if="error" class="callout bad" role="alert">
      <span class="ci">❌</span><div>{{ error }}</div>
    </div>

    <div class="blk">
      <header>🔎 筛选</header>
      <div class="blk-body filters">
        <label>
          <span>级别</span>
          <select v-model="level" class="inp" :disabled="busy" @change="applyFilters">
            <option value="">全部</option>
            <option value="info">信息</option>
            <option value="warning">警告</option>
            <option value="error">错误</option>
          </select>
        </label>

        <label>
          <span>事件</span>
          <select v-model="event" class="inp" :disabled="busy" @change="applyFilters">
            <option v-for="option in EVENT_OPTIONS" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
        </label>

        <label>
          <span>来源</span>
          <select v-model="source" class="inp" :disabled="busy" @change="applyFilters">
            <option v-for="option in SOURCE_OPTIONS" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
        </label>

        <button class="btn ghost" type="button" :disabled="busy" @click="run(fetchPage)">
          刷新
        </button>
      </div>
    </div>

    <div class="blk">
      <header>📜 日志 <span class="tiny" v-if="page !== null">共 {{ total }} 条</span></header>
      <div class="blk-body">
        <p v-if="busy && page === null" class="dim">正在加载日志…</p>
        <p v-else-if="page !== null && total === 0" class="empty">没有符合条件的日志</p>
        <template v-else-if="page !== null">
          <table class="logs">
            <thead>
              <tr>
                <th class="col-time">时间</th>
                <th class="col-level">级别</th>
                <th class="col-event">事件</th>
                <th class="col-message">摘要</th>
                <th class="col-source">来源</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="item in items" :key="item.id">
                <tr
                  class="row"
                  :class="{ open: expandedId === item.id }"
                  :title="item.detail === null ? '没有详情' : '点击查看详情'"
                  @click="toggle(item.id)"
                >
                  <td class="col-time mono">{{ formatStamp(item.ts) }}</td>
                  <td class="col-level">
                    <span class="tag" :class="levelKind(item.level)">{{ levelLabel(item.level) }}</span>
                  </td>
                  <td class="col-event mono">{{ item.event }}</td>
                  <td class="col-message">{{ item.message }}</td>
                  <td class="col-source mono">{{ item.source }}</td>
                </tr>
                <tr v-if="expandedId === item.id" class="detail-row">
                  <td colspan="5">
                    <div class="detail">
                      <span class="detail-h">详情</span>
                      <pre v-if="item.detail !== null" class="detail-body">{{ item.detail }}</pre>
                      <span v-else class="dim">这条日志没有详情。</span>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>

          <div class="pager">
            <span class="tiny">第 {{ rangeStart }}–{{ rangeEnd }} 条，共 {{ total }} 条</span>
            <span class="pager-btns">
              <button class="btn ghost" type="button" :disabled="busy || !hasPrev" @click="prev">
                上一页
              </button>
              <button class="btn ghost" type="button" :disabled="busy || !hasNext" @click="next">
                下一页
              </button>
            </span>
          </div>
        </template>
        <p v-else class="dim">正在加载日志…</p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.filters { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0.75rem; }
.filters label { display: flex; flex-direction: column; gap: 0.25rem; font-size: var(--meta); color: var(--text3); }
.filters .inp { min-width: 9rem; }

.empty { margin: 0; padding: 1rem 0; color: var(--text2); text-align: center; }

.logs { width: 100%; border-collapse: collapse; }
.logs th {
  text-align: left; font-weight: 600; color: var(--text3); font-size: var(--meta);
  padding: 0.375rem 0.5rem; border-bottom: 1px solid var(--line); white-space: nowrap;
}
.logs td { padding: 0.5rem; border-bottom: 1px solid var(--line); vertical-align: top; }
.col-time { width: 11rem; white-space: nowrap; }
.col-level { width: 5rem; }
.col-event { width: 11rem; }
.col-source { width: 7rem; }
.col-message { word-break: break-word; }

.row { cursor: pointer; }
.row:hover { background: var(--hover); }
.row.open { background: var(--hover); }
.mono { font-family: ui-monospace, monospace; }

.detail-row td { background: var(--panel-alt); }
.detail { display: flex; flex-direction: column; gap: 0.25rem; }
.detail-h { font-size: var(--meta); color: var(--text3); }
.detail-body {
  margin: 0; padding: 0.5rem 0.625rem; border-radius: var(--r); background: var(--panel);
  border: 1px solid var(--line); white-space: pre-wrap; word-break: break-word;
  font-family: ui-monospace, monospace; font-size: var(--meta);
}

.pager { display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-top: 0.75rem; }
.pager-btns { display: flex; gap: 0.5rem; }

@media (max-width: 768px) {
  .col-source, .col-event { display: none; }
}
</style>
