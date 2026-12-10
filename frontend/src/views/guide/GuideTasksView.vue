<script setup lang="ts">
/**
 * 指导者任务页：布置任务（选学习者 / 图谱选点器 / 题量 / 截止）+ AI 建议 +
 * 已布置任务的进度（Story 14、27）。
 *
 * 「AI 建议、人拍板」（spec 实现决策 16）：AI 只把草案填进表单并说明依据，
 * 点「布置任务」才真的落库——按钮上的分工就是这个页面的全部设计意图。
 */
import { computed, onMounted, ref, watch } from 'vue'

import { fetchKnowledgeGraph, type KnowledgeGraph, type Task } from '../../api'
import { type BoundLearner } from '../../auth'
import {
  assignTask,
  cancelTask,
  courseOrder,
  draftTask,
  loadGuideTasks,
  prerequisiteNames,
  type TaskDraft,
} from '../../guide'
import { ApiError } from '../../http'
import { formatMoment, isOverdue } from '../../time'

const props = defineProps<{ learners: BoundLearner[] }>()

const tasks = ref<Task[]>([])
const graph = ref<KnowledgeGraph | null>(null)
const learnerId = ref('')
const pointId = ref('')
const targetCount = ref(6)
const dueAt = ref('')
const scheduleNote = ref('')
const draft = ref<TaskDraft | null>(null)
const error = ref('')
const busy = ref(false)

/** 课程顺序的知识点：选点器按孩子实际会走的先后排，不按 JSON 的随手顺序。 */
const points = computed(() => (graph.value === null ? [] : courseOrder(graph.value)))

const nameOf = computed(() => {
  const names = new Map(props.learners.map((entry) => [entry.learner_id, entry.username]))
  return (id: string): string => names.get(id) ?? '已解绑的学习者'
})

function taskState(task: Task): { label: string; kind: string } {
  if (task.cancelled_at !== null) return { label: '已撤销', kind: '' }
  if (task.completed) return { label: '已完成', kind: 'ok' }
  if (isOverdue(task.due_at)) return { label: '已过期', kind: 'bad' }
  return { label: '进行中', kind: 'warn' }
}

function progressOf(task: Task): number {
  if (task.target_count <= 0) return 100
  return Math.min(100, Math.round((task.answered_count / task.target_count) * 100))
}

/** 选点器上每个知识点下面那行小字：先练什么，或者「无先修」。 */
function prereqText(pointId: string): string {
  if (graph.value === null) return ''
  const names = prerequisiteNames(graph.value, pointId)
  return names.length === 0 ? '无先修' : `先修：${names.join('、')}`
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

async function refresh(): Promise<void> {
  tasks.value = await loadGuideTasks()
}

/** 换学习者时把上一位的草案清掉：那是给上一个孩子算的依据，留着会误导。 */
function switchLearner(): void {
  draft.value = null
  scheduleNote.value = ''
}

function suggest(): void {
  if (learnerId.value === '') {
    error.value = '先选一位学习者'
    return
  }
  void run(async () => {
    const advice = await draftTask(learnerId.value, scheduleNote.value)
    draft.value = advice
    pointId.value = advice.knowledge_point.id
    targetCount.value = advice.target_count
  })
}

function assign(): void {
  if (learnerId.value === '') {
    error.value = '先选一位学习者'
    return
  }
  if (pointId.value === '') {
    error.value = '先选一个知识点'
    return
  }
  if (!Number.isInteger(targetCount.value) || targetCount.value < 1 || targetCount.value > 100) {
    error.value = '题量要是 1–100 之间的整数'
    return
  }
  const due = dueAt.value === '' ? null : new Date(dueAt.value)
  if (due !== null && due.getTime() <= Date.now()) {
    error.value = '截止时间要晚于现在'
    return
  }
  void run(async () => {
    await assignTask({
      learner_id: learnerId.value,
      knowledge_point_id: pointId.value,
      target_count: targetCount.value,
      due_at: due,
    })
    await refresh()
    // 草案已生效，清掉依据提示：留着会让人以为还有一条没布置的草案。
    draft.value = null
    scheduleNote.value = ''
  })
}

function revoke(task: Task): void {
  if (!window.confirm(`撤销「${task.knowledge_point.name}」这条任务吗？孩子会回到系统安排。`)) {
    return
  }
  void run(async () => {
    await cancelTask(task.id)
    await refresh()
  })
}

onMounted(() => {
  void run(async () => {
    const [loadedTasks, loadedGraph] = await Promise.all([loadGuideTasks(), fetchKnowledgeGraph()])
    tasks.value = loadedTasks
    graph.value = loadedGraph
    learnerId.value = props.learners[0]?.learner_id ?? ''
    pointId.value = points.value[0]?.id ?? ''
  })
})

// 打开页面时学习者列表可能还在路上：等它到位再把第一位选上，别让表单空着。
watch(
  () => props.learners,
  (list) => {
    if (learnerId.value === '' && list.length > 0) learnerId.value = list[0]?.learner_id ?? ''
  },
)
</script>

<template>
  <section>
    <div class="page-title">任务</div>
    <div class="page-sub">
      给孩子布置练习：选一个知识点、定个题量。没把握就点「AI 建议」，它会按掌握度与学校进度起一份草案。
    </div>

    <div v-if="error" class="callout bad">
      <span class="ci">❌</span><div>{{ error }}</div>
    </div>

    <div v-if="learners.length === 0" class="callout tip">
      <span class="ci">💡</span>
      <div>还没有绑定学习者。先到总览页凭 6 位邀请码添加，再回来布置任务。</div>
    </div>

    <div v-else class="blk">
      <header>➕ 布置任务</header>
      <div class="blk-body form">
        <label>
          <span>学习者</span>
          <select v-model="learnerId" class="inp" @change="switchLearner">
            <option v-for="entry in learners" :key="entry.learner_id" :value="entry.learner_id">
              {{ entry.username }}
            </option>
          </select>
        </label>

        <label>
          <span>学校进度（可不填，供 AI 建议参考）</span>
          <input
            v-model="scheduleNote"
            class="inp wide"
            type="text"
            placeholder="如：这周学校在学凑十法"
          />
        </label>

        <div class="picker">
          <div class="picker-h">知识点（按课程顺序，括号里是先修）</div>
          <div class="picker-grid">
            <button
              v-for="point in points"
              :key="point.id"
              class="point"
              :class="{ on: pointId === point.id }"
              type="button"
              @click="pointId = point.id"
            >
              <b>{{ point.name }}</b>
              <span class="tiny">{{ prereqText(point.id) }}</span>
            </button>
          </div>
        </div>

        <div class="row">
          <label class="inline">
            <span>题量</span>
            <input v-model.number="targetCount" class="inp count" type="number" min="1" max="100" />
          </label>
          <label class="inline">
            <span>截止（可不填）</span>
            <input v-model="dueAt" class="inp" type="datetime-local" />
          </label>
        </div>

        <div class="row">
          <button class="btn ghost" type="button" :disabled="busy" @click="suggest">✨ AI 建议</button>
          <button class="btn" type="button" :disabled="busy" @click="assign">布置任务</button>
        </div>

        <div v-if="draft" class="callout tip" role="status">
          <span class="ci">{{ draft.degraded ? '⚠️' : '✨' }}</span>
          <div>
            <b>{{ draft.knowledge_point.name }} · {{ draft.target_count }} 题</b>
            <span v-if="draft.degraded" class="tag warn">备用草案</span>
            <p class="draft-reason">{{ draft.reason }}</p>
            <p class="tiny">已填进上面的表单，改完点「布置任务」才生效。</p>
          </div>
        </div>
      </div>
    </div>

    <div class="blk">
      <header>📋 已布置 {{ tasks.length }} 条</header>
      <div class="blk-body">
        <p v-if="tasks.length === 0" class="dim">还没有布置过任务。</p>
        <template v-else>
          <div v-for="task in tasks" :key="task.id" class="task-row">
            <div class="task-head">
              <b>{{ task.knowledge_point.name }}</b>
              <span class="tag" :class="taskState(task).kind">{{ taskState(task).label }}</span>
              <span class="tiny">{{ nameOf(task.learner_id) }} · {{ task.answered_count }} / {{ task.target_count }} 题</span>
              <span v-if="task.due_at" class="tiny">{{ formatMoment(task.due_at) }} 前</span>
            </div>
            <div class="bar task-bar"><i :style="{ width: `${progressOf(task)}%` }"></i></div>
            <button
              v-if="task.cancelled_at === null && !task.completed"
              class="btn danger small"
              type="button"
              :disabled="busy"
              @click="revoke(task)"
            >
              撤销
            </button>
          </div>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.form { display: flex; flex-direction: column; align-items: flex-start; gap: 0.75rem; }
.form label { display: flex; flex-direction: column; gap: 0.25rem; font-size: var(--meta2); }
.form .inp { min-width: 12rem; }
.form .inp.wide { width: min(26rem, 100%); }
.form .inp.count { width: 6rem; min-width: 0; }
.row .inline { flex-direction: row; align-items: center; gap: 0.5rem; }

.picker { width: 100%; }
.picker-h { font-size: var(--meta); color: var(--text3); margin-bottom: 0.375rem; }
.picker-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr)); gap: 0.375rem; }
.point {
  display: flex; flex-direction: column; gap: 0.125rem; text-align: left;
  border: 1px solid var(--line); border-radius: var(--r); background: #fff;
  padding: 0.5rem 0.625rem; min-height: 2.75rem; cursor: pointer; color: var(--text);
  font-size: var(--meta2);
}
.point:hover { background: var(--hover); }
.point.on { border-color: var(--blue); box-shadow: inset 0 0 0 1px var(--blue); }

.draft-reason { margin: 0.25rem 0; font-size: var(--meta2); }

.task-row { padding: 0.5rem 0; }
.task-row + .task-row { border-top: 1px solid var(--line); }
.task-head { display: flex; flex-wrap: wrap; gap: 0.375rem 0.625rem; align-items: baseline; }
.task-bar { display: block; max-width: 21.25rem; margin: 0.375rem 0; }
.btn.small { padding: 0.25rem 0.75rem; font-size: var(--meta); min-height: 2.25rem; }
</style>
