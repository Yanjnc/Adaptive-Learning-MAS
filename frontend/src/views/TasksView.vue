<script setup lang="ts">
/**
 * 学习者任务页：指导者布置的学习任务，分「进行中」与「已完成」（Story 16）。
 *
 * 只读：孩子能看、能点「继续练习」去做，但改不了题量与截止。进度与练习页
 * 页首、指导者任务页是同一个数——它由答题记录推演，三处不会各说各话。
 */
import { computed, onMounted, ref } from 'vue'

import { fetchProgress, fetchTasks, masteryPercent, type Task } from '../api'
import { getLearnerId } from '../learner'
import { formatDay, formatMoment, isOverdue } from '../time'

const emit = defineEmits<{ navigate: [view: 'practice'] }>()

const learnerId = getLearnerId()
const tasks = ref<Task[]>([])
/** 此刻真正排进学习循环的任务 ID：只有它配「继续练习」，别让孩子点进另一条任务。 */
const activeTaskId = ref<number | null>(null)
const error = ref('')
const loading = ref(true)

const open = computed(() => tasks.value.filter((task) => !task.completed))
const done = computed(() => tasks.value.filter((task) => task.completed))

/** 这条任务的进度条百分比：做到 100% 即完成，超额也不越界。 */
function progressOf(task: Task): number {
  if (task.target_count <= 0) return 100
  return masteryPercent(Math.min(1, task.answered_count / task.target_count))
}

onMounted(async () => {
  try {
    // 任务列表与「现在正练哪条」一起取：多任务按截止排序，只有排到的那条才
    // 配「继续练习」入口，点别的任务进去练到另一条会让人摸不着头脑。
    const [loaded, progress] = await Promise.all([
      fetchTasks(learnerId),
      fetchProgress(learnerId),
    ])
    tasks.value = loaded
    activeTaskId.value = progress.task?.id ?? null
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '加载任务失败'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <section>
    <div class="page-title">任务</div>
    <div class="page-sub">指导者布置给你的练习。做完这些题，系统会接着安排下一段学习。</div>

    <p v-if="error" class="error">{{ error }}</p>
    <p v-else-if="loading" class="loading">正在加载任务…</p>

    <template v-else>
      <div v-if="open.length === 0" class="callout tip">
        <span class="ci">💡</span>
        <div>现在没有进行中的任务。先去练习页练着，系统会按你的掌握度安排下一步。</div>
      </div>

      <div v-for="task in open" :key="task.id" class="blk">
        <header>
          <span>✅ {{ task.knowledge_point.name }}</span>
          <span class="tag">{{ task.answered_count }} / {{ task.target_count }} 题</span>
          <span v-if="task.due_at && isOverdue(task.due_at)" class="tag bad">已过期</span>
          <span v-else-if="task.due_at" class="tag warn">{{ formatMoment(task.due_at) }} 前</span>
        </header>
        <div class="blk-body">
          <div class="bar task-bar"><i :style="{ width: `${progressOf(task)}%` }"></i></div>
          <p class="tiny">
            还有 {{ Math.max(0, task.target_count - task.answered_count) }} 题 ·
            {{ task.guide_name }}布置
          </p>
          <button
            v-if="activeTaskId === task.id"
            class="btn"
            type="button"
            @click="emit('navigate', 'practice')"
          >
            继续练习
          </button>
          <p v-else class="tiny">排在前面的任务做完，就轮到这条。</p>
        </div>
      </div>

      <details v-if="done.length > 0" class="blk">
        <summary>🏁 已完成 {{ done.length }} 条</summary>
        <div class="blk-body">
          <div v-for="task in done" :key="task.id" class="done-row">
            <span class="name">{{ task.knowledge_point.name }}</span>
            <span class="tiny">
              {{ task.answered_count }} / {{ task.target_count }} 题 · {{ task.guide_name }}布置 ·
              {{ formatDay(task.created_at) }}布置
            </span>
          </div>
        </div>
      </details>
    </template>
  </section>
</template>

<style scoped>
.task-bar { display: block; max-width: 21.25rem; margin: 0.25rem 0 0.5rem; }
.done-row { display: flex; flex-wrap: wrap; gap: 0.25rem 0.75rem; align-items: baseline; padding: 0.3125rem 0; }
.done-row + .done-row { border-top: 1px solid var(--line); }
.done-row .name { font-size: var(--meta2); font-weight: 600; }
</style>
