<script setup lang="ts">
/**
 * 教材语料与图谱构建页（#8 B）：上传教材/课表 → AI 草案 → 逐条审核入库。
 *
 * 「AI 生成草案，人来审核」（spec 实现决策 16）：上传后先看到 AI 抽出的知识点、
 * 先修边、教材片段与映射；每条都能展开改关键字段再「接受」，或直接「拒绝」。
 * 接受先修边后后端会让新边立即生效，本页顺带刷新图谱与片段列表。
 */
import { computed, onMounted, ref } from 'vue'

import { fetchKnowledgeGraph, type KnowledgeGraph } from '../../api'
import {
  acceptCorpusDraft,
  acceptPointPackage,
  generatePointPackage,
  listCorpusDrafts,
  listCorpusFragments,
  listCorpusUploads,
  listPointPackages,
  rejectCorpusDraft,
  rejectPointPackage,
  uploadCorpusFile,
  type CorpusDraft,
  type CorpusDraftKind,
  type CorpusFragment,
  type CorpusPointPackage,
  type CorpusUploadSummary,
  type PointPackageStatus,
} from '../../corpus'
import { ApiError } from '../../http'

const KIND_ORDER: CorpusDraftKind[] = ['knowledge_point', 'edge', 'fragment', 'mapping']
const KIND_LABEL: Record<CorpusDraftKind, string> = {
  knowledge_point: '知识点',
  edge: '先修边',
  fragment: '教材片段',
  mapping: '映射',
}

interface DraftField {
  key: string
  label: string
  multiline?: boolean
}

const FIELDS: Record<CorpusDraftKind, DraftField[]> = {
  knowledge_point: [
    { key: 'name', label: '知识点名称' },
    { key: 'suggested_id', label: '知识点 ID' },
  ],
  edge: [
    { key: 'source_id_or_name', label: '先修点（起点）' },
    { key: 'target_id_or_name', label: '后继点（终点）' },
  ],
  fragment: [
    { key: 'title', label: '片段标题' },
    { key: 'text', label: '片段正文', multiline: true },
  ],
  mapping: [
    { key: 'knowledge_point_id_or_name', label: '知识点（ID 或名称）' },
    { key: 'fragment_title', label: '片段标题' },
  ],
}

const uploads = ref<CorpusUploadSummary[]>([])
const selectedUpload = ref<number | null>(null)
const drafts = ref<CorpusDraft[]>([])
const edits = ref<Record<number, Record<string, string>>>({})
const fragments = ref<CorpusFragment[]>([])
const pointPackages = ref<CorpusPointPackage[]>([])
const graph = ref<KnowledgeGraph | null>(null)
const filterPointId = ref('')
const pickedFile = ref<File | null>(null)
const degraded = ref(false)
const error = ref('')
const notice = ref('')
const busy = ref(false)

const pointNames = computed(() => {
  const names = new Map<string, string>()
  for (const point of graph.value?.knowledge_points ?? []) names.set(point.id, point.name)
  return names
})

const groups = computed(() =>
  KIND_ORDER.map((kind) => ({
    kind,
    label: KIND_LABEL[kind],
    items: drafts.value.filter((draft) => draft.kind === kind),
  })).filter((group) => group.items.length > 0),
)

function pointName(id: string): string {
  return pointNames.value.get(id) ?? id
}

function fieldValue(draft: CorpusDraft, key: string): string {
  const value = draft.payload[key]
  return typeof value === 'string' ? value : ''
}

function statusTag(status: string): { label: string; kind: string } {
  if (status === 'accepted') return { label: '已接受', kind: 'ok' }
  if (status === 'rejected') return { label: '已拒绝', kind: 'bad' }
  return { label: '待审核', kind: 'warn' }
}

function packageStatusTag(status: PointPackageStatus): { label: string; kind: string } {
  if (status === 'accepted') return { label: '已启用', kind: 'ok' }
  if (status === 'rejected') return { label: '已拒绝', kind: 'bad' }
  if (status === 'pending') return { label: '待审核', kind: 'warn' }
  return { label: '未生成', kind: 'warn' }
}

function difficultyLabel(value: string): string {
  if (value === 'low') return '低档'
  if (value === 'medium') return '中档'
  if (value === 'high') return '高档'
  return value
}

function preview(draft: CorpusDraft): string {
  switch (draft.kind) {
    case 'knowledge_point':
      return `${fieldValue(draft, 'name')}（${fieldValue(draft, 'suggested_id')}）`
    case 'edge':
      return `${fieldValue(draft, 'source_id_or_name')} → ${fieldValue(draft, 'target_id_or_name')}`
    case 'fragment':
      return fieldValue(draft, 'title')
    case 'mapping':
      return `${fieldValue(draft, 'knowledge_point_id_or_name')} ↔ ${fieldValue(draft, 'fragment_title')}`
  }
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

function initEdits(): void {
  const next: Record<number, Record<string, string>> = {}
  for (const draft of drafts.value) {
    const fields: Record<string, string> = {}
    for (const field of FIELDS[draft.kind]) fields[field.key] = fieldValue(draft, field.key)
    next[draft.id] = fields
  }
  edits.value = next
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  pickedFile.value = input.files?.[0] ?? null
  notice.value = ''
  degraded.value = false
}

function upload(): void {
  const file = pickedFile.value
  if (file === null) {
    error.value = '先选一个 PDF、TXT 或 Markdown 文件'
    return
  }
  void run(async () => {
    const result = await uploadCorpusFile(file)
    selectedUpload.value = result.upload_id
    drafts.value = result.drafts
    degraded.value = result.degraded
    notice.value = result.degraded
      ? 'AI 草案暂时不可用，已按标题行切出教材片段；知识点与先修边请人工补充。'
      : `已生成 ${result.drafts.length} 条草案，逐条审核后入库。`
    initEdits()
    uploads.value = await listCorpusUploads()
    fragments.value = await listCorpusFragments(filterPointId.value === '' ? null : filterPointId.value)
  })
}

async function loadDrafts(uploadId: number): Promise<void> {
  selectedUpload.value = uploadId
  drafts.value = await listCorpusDrafts(uploadId)
  degraded.value = false
  notice.value = ''
  initEdits()
}

function selectUpload(uploadId: number): void {
  void run(() => loadDrafts(uploadId))
}

function overrideOf(draft: CorpusDraft): Record<string, string> {
  const values = edits.value[draft.id] ?? {}
  const overrides: Record<string, string> = {}
  for (const field of FIELDS[draft.kind]) overrides[field.key] = values[field.key] ?? ''
  return overrides
}

function accept(draft: CorpusDraft): void {
  void run(async () => {
    const result = await acceptCorpusDraft(draft.id, overrideOf(draft))
    const stored = drafts.value.find((item) => item.id === draft.id)
    if (stored !== undefined) {
      stored.status = result.status
      stored.reviewed_at = result.reviewed_at
    }
    notice.value = result.message
    uploads.value = await listCorpusUploads()
    pointPackages.value = await listPointPackages()
    if (result.needs_graph_refresh) graph.value = await fetchKnowledgeGraph()
    fragments.value = await listCorpusFragments(
      filterPointId.value === '' ? null : filterPointId.value,
    )
  })
}

function reject(draft: CorpusDraft): void {
  if (!window.confirm(`拒绝这条「${KIND_LABEL[draft.kind]}」草案吗？`)) return
  void run(async () => {
    await rejectCorpusDraft(draft.id)
    const stored = drafts.value.find((item) => item.id === draft.id)
    if (stored !== undefined) stored.status = 'rejected'
    uploads.value = await listCorpusUploads()
    pointPackages.value = await listPointPackages()
  })
}

function generatePackage(item: CorpusPointPackage): void {
  void run(async () => {
    const result = await generatePointPackage(item.knowledge_point_id)
    const index = pointPackages.value.findIndex(
      (entry) => entry.knowledge_point_id === item.knowledge_point_id,
    )
    if (index !== -1) pointPackages.value[index] = result
    notice.value = `已为「${item.knowledge_point_name}」生成题包草案，请审核后启用。`
  })
}

function acceptPackage(item: CorpusPointPackage): void {
  void run(async () => {
    const result = await acceptPointPackage(item.knowledge_point_id)
    const stored = pointPackages.value.find(
      (entry) => entry.knowledge_point_id === item.knowledge_point_id,
    )
    if (stored !== undefined) {
      stored.status = result.status
      stored.reviewed_at = result.reviewed_at
    }
    notice.value = result.message
    if (result.needs_graph_refresh) graph.value = await fetchKnowledgeGraph()
    fragments.value = await listCorpusFragments(
      filterPointId.value === '' ? null : filterPointId.value,
    )
  })
}

function rejectPackage(item: CorpusPointPackage): void {
  if (!window.confirm(`拒绝「${item.knowledge_point_name}」的题包草案吗？`)) return
  void run(async () => {
    const result = await rejectPointPackage(item.knowledge_point_id)
    const stored = pointPackages.value.find(
      (entry) => entry.knowledge_point_id === item.knowledge_point_id,
    )
    if (stored !== undefined) {
      stored.status = result.status
      stored.reviewed_at = result.reviewed_at
    }
    notice.value = `已拒绝「${item.knowledge_point_name}」的题包。`
  })
}

function loadFragments(): void {
  void run(async () => {
    fragments.value = await listCorpusFragments(
      filterPointId.value === '' ? null : filterPointId.value,
    )
  })
}

onMounted(() => {
  void run(async () => {
    const [loadedUploads, loadedGraph, loadedFragments, loadedPackages] = await Promise.all([
      listCorpusUploads(),
      fetchKnowledgeGraph(),
      listCorpusFragments(null),
      listPointPackages(),
    ])
    uploads.value = loadedUploads
    graph.value = loadedGraph
    fragments.value = loadedFragments
    pointPackages.value = loadedPackages
    if (loadedUploads.length > 0) await loadDrafts(loadedUploads[0]!.id)
  })
})
</script>

<template>
  <section>
    <div class="page-title">教材语料</div>
    <div class="page-sub">
      上传教材或课表，由 AI 起草知识点、先修边与教材片段映射，逐条审核后入库。不使用向量库，片段按知识点映射查取。
    </div>

    <div v-if="error" class="callout bad">
      <span class="ci">❌</span><div>{{ error }}</div>
    </div>
    <div v-if="notice" class="callout tip">
      <span class="ci">{{ degraded ? '⚠️' : '💡' }}</span><div>{{ notice }}</div>
    </div>

    <div class="blk">
      <header>📄 上传教材 / 课表</header>
      <div class="blk-body corpus-form">
        <input
          class="inp"
          type="file"
          accept=".pdf,.txt,.md"
          :disabled="busy"
          @change="onFileChange"
        />
        <button class="btn" type="button" :disabled="busy || pickedFile === null" @click="upload">
          上传并起草
        </button>
        <p class="tiny">支持 PDF（文字版）、TXT、Markdown；单文件不超过 2 MB。扫描件或加密 PDF 请换文字版。</p>
      </div>
    </div>

    <div class="blk">
      <header>🗂 历次上传</header>
      <div class="blk-body">
        <p v-if="uploads.length === 0" class="dim">还没有上传过教材。</p>
        <div v-else class="upload-list">
          <button
            v-for="item in uploads"
            :key="item.id"
            class="upload-row"
            :class="{ on: selectedUpload === item.id }"
            type="button"
            :disabled="busy"
            @click="selectUpload(item.id)"
          >
            <b>{{ item.filename }}</b>
            <span class="tiny">草案 {{ item.draft_count }} 条 · 待审 {{ item.pending_count }} 条</span>
          </button>
        </div>
      </div>
    </div>

    <div v-if="drafts.length > 0" class="blk">
      <header>📝 草案（{{ drafts.length }} 条）</header>
      <div class="blk-body">
        <div v-for="group in groups" :key="group.kind" class="group">
          <div class="group-h">{{ group.label }} · {{ group.items.length }} 条</div>
          <details v-for="draft in group.items" :key="draft.id" class="draft">
            <summary>
              <span class="grow">{{ preview(draft) }}</span>
              <span class="tag" :class="statusTag(draft.status).kind">{{ statusTag(draft.status).label }}</span>
            </summary>
            <div class="draft-body">
              <label v-for="field in FIELDS[draft.kind]" :key="field.key" class="field">
                <span>{{ field.label }}</span>
                <textarea
                  v-if="field.multiline"
                  v-model="edits[draft.id]![field.key]"
                  class="inp"
                  rows="3"
                  :disabled="draft.status !== 'pending' || busy"
                ></textarea>
                <input
                  v-else
                  v-model="edits[draft.id]![field.key]"
                  class="inp"
                  type="text"
                  :disabled="draft.status !== 'pending' || busy"
                />
              </label>
              <div v-if="draft.status === 'pending'" class="row">
                <button class="btn" type="button" :disabled="busy" @click="accept(draft)">
                  接受并入库
                </button>
                <button class="btn danger" type="button" :disabled="busy" @click="reject(draft)">
                  拒绝
                </button>
              </div>
              <p v-else class="tiny">
                已于 {{ draft.reviewed_at }} 处理；如需纠正，请重新上传并接受更正后的草案。
              </p>
            </div>
          </details>
        </div>
      </div>
    </div>

    <div class="blk">
      <header>🧩 新知识点题包（{{ pointPackages.length }} 个）</header>
      <div class="blk-body">
        <p class="tiny">
          上传教材并接受新知识点后，可在这里生成例题、三档练习题与难度带；审核接受后该知识点进入图谱与学习循环。
        </p>
        <p v-if="pointPackages.length === 0" class="dim">还没有已登记的新知识点。</p>
        <div v-for="item in pointPackages" :key="item.knowledge_point_id" class="pkg">
          <div class="pkg-head">
            <b>{{ item.knowledge_point_name }}</b>
            <span class="tiny dim">{{ item.knowledge_point_id }}</span>
            <span class="tag" :class="packageStatusTag(item.status).kind">
              {{ packageStatusTag(item.status).label }}
            </span>
          </div>
          <div class="row">
            <button
              v-if="item.status === 'missing' || item.status === 'rejected'"
              class="btn"
              type="button"
              :disabled="busy"
              @click="generatePackage(item)"
            >
              {{ item.status === 'rejected' ? '重新生成题包' : '生成题包' }}
            </button>
            <template v-if="item.status === 'pending'">
              <button class="btn" type="button" :disabled="busy" @click="acceptPackage(item)">
                接受并启用
              </button>
              <button
                class="btn danger"
                type="button"
                :disabled="busy"
                @click="rejectPackage(item)"
              >
                拒绝
              </button>
            </template>
            <span v-if="item.status === 'accepted'" class="tiny dim">
              已启用：例题、三档题与难度带已合并进知识图谱。
            </span>
          </div>
          <details v-if="item.payload" class="pkg-body">
            <summary>查看题包内容</summary>
            <p class="tiny">
              <b>例题：</b>{{ item.payload.example.stem }}<br />
              {{ item.payload.example.explanation }}
            </p>
            <ul class="pkg-questions">
              <li v-for="question in item.payload.questions" :key="question.stem">
                <span class="tag">{{ difficultyLabel(question.difficulty) }}</span>
                {{ question.stem }}（答案：{{ question.answer }}）
              </li>
            </ul>
            <p class="tiny">
              <span
                v-for="(band, tier) in item.payload.difficulty_bands"
                :key="tier"
                class="pkg-band"
              >
                {{ difficultyLabel(tier) }}：项数 {{ band.terms.join('/') }} · 操作数 ≤
                {{ band.max_operand }} · 结果 ≤ {{ band.max_result }}
              </span>
            </p>
          </details>
        </div>
      </div>
    </div>

    <div class="blk">
      <header>📚 已入库片段（{{ fragments.length }} 条）</header>
      <div class="blk-body">
        <label class="inline">
          <span>按知识点筛选</span>
          <select v-model="filterPointId" class="inp" :disabled="busy" @change="loadFragments">
            <option value="">全部知识点</option>
            <option
              v-for="point in graph?.knowledge_points ?? []"
              :key="point.id"
              :value="point.id"
            >
              {{ point.name }}
            </option>
          </select>
        </label>
        <p v-if="fragments.length === 0" class="dim">还没有入库的片段。</p>
        <div v-for="fragment in fragments" :key="fragment.id" class="fragment">
          <div class="frag-head">
            <b>{{ fragment.title }}</b>
            <span
              v-for="pointId in fragment.knowledge_point_ids"
              :key="pointId"
              class="tag ok"
            >{{ pointName(pointId) }}</span>
          </div>
          <p class="frag-text">{{ fragment.text }}</p>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.corpus-form { display: flex; flex-direction: column; align-items: flex-start; gap: 0.625rem; }
.corpus-form > .inp { width: min(26rem, 100%); }

.upload-list { display: flex; flex-direction: column; gap: 0.375rem; }
.upload-row {
  display: flex; flex-direction: column; gap: 0.125rem; text-align: left;
  border: 1px solid var(--line); border-radius: var(--r); background: var(--panel);
  padding: 0.5rem 0.625rem; cursor: pointer; color: var(--text); font-size: var(--meta2);
  min-height: 2.75rem;
}
.upload-row:hover { background: var(--hover); }
.upload-row.on { border-color: var(--blue); box-shadow: inset 0 0 0 1px var(--blue); }

.group + .group { margin-top: 0.75rem; }
.group-h { font-size: var(--meta); color: var(--text3); margin-bottom: 0.375rem; }

.draft { border-top: 1px solid var(--line); padding: 0.375rem 0; }
.draft > summary {
  display: flex; gap: 0.5rem; align-items: baseline; cursor: pointer;
  min-height: 2.25rem; list-style: none;
}
.draft > summary .grow { flex: 1; }
.draft-body { padding: 0.375rem 0 0.5rem 1rem; }
.field { display: flex; flex-direction: column; gap: 0.25rem; margin-bottom: 0.5rem; font-size: var(--meta2); }
.field .inp { width: min(32rem, 100%); resize: vertical; }
.row .inline { flex-direction: row; align-items: center; gap: 0.5rem; font-size: var(--meta2); }

.fragment { padding: 0.5rem 0; }
.fragment + .fragment { border-top: 1px solid var(--line); }
.frag-head { display: flex; flex-wrap: wrap; gap: 0.375rem; align-items: baseline; }
.frag-text { margin: 0.25rem 0 0; font-size: var(--meta2); white-space: pre-wrap; }

.pkg { border-top: 1px solid var(--line); padding: 0.5rem 0; }
.pkg:first-of-type { border-top: none; }
.pkg-head { display: flex; flex-wrap: wrap; gap: 0.375rem; align-items: baseline; margin-bottom: 0.375rem; }
.pkg-body { margin-top: 0.375rem; font-size: var(--meta2); }
.pkg-body > summary { cursor: pointer; min-height: 2rem; }
.pkg-questions { margin: 0.375rem 0; padding-left: 1.1rem; display: flex; flex-direction: column; gap: 0.25rem; }
.pkg-band { display: inline-block; margin-right: 0.75rem; }
</style>
