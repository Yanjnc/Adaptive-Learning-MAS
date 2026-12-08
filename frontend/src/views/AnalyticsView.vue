<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getLearnerId } from '../learner'

interface KnowledgePoint {
  id: string
  name: string
}

interface MasteryEntry {
  knowledge_point: KnowledgePoint
  /** 0–1 的滑动窗口正确率；null 表示还没练过、没有估计。 */
  mastery: number | null
}

interface Progress {
  knowledge_point: KnowledgePoint
  mastered_points: number
  total_points: number
  completed: boolean
  mastery: MasteryEntry[]
}

const learnerId = getLearnerId()
const progress = ref<Progress | null>(null)
const error = ref('')

onMounted(load)

async function load(): Promise<void> {
  try {
    const response = await fetch('/api/progress', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载进度失败（${response.status}）`)
    progress.value = (await response.json()) as Progress
    error.value = ''
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '加载进度失败'
  }
}

function masteryPercent(mastery: number): number {
  return Math.round(mastery * 100)
}

const headerLine = computed(() => {
  if (progress.value === null) return ''
  const p = progress.value
  return `已掌握 ${p.mastered_points} / ${p.total_points} 个知识点 · 正在学：${p.knowledge_point.name} · 达标线 80%（竖线）`
})
</script>

<template>
  <section class="analytics-page">
    <div class="page-title">学习分析</div>
    <div class="page-sub">同一页，不同视图——演示范围先有掌握度视图</div>

    <p v-if="error" class="error">{{ error }}</p>
    <p v-else-if="!progress" class="loading">正在加载学习分析…</p>

    <template v-else>
      <div class="viewbar">
        <button class="on" type="button">掌握度</button>
        <button type="button" disabled>正确率趋势<span class="lock">完整范围</span></button>
        <button type="button" disabled>答题量与时间<span class="lock">完整范围</span></button>
        <button type="button" disabled>知识图谱<span class="lock">完整范围</span></button>
      </div>

      <p v-if="progress.completed" class="callout ok">
        <span class="ci">🎉</span>
        <div>全部知识点都练完啦！可以继续温故。</div>
      </p>

      <p class="tiny">{{ headerLine }}</p>

      <div
        v-for="entry in progress.mastery"
        :key="entry.knowledge_point.id"
        class="barrow"
        :class="{ learning: entry.knowledge_point.id === progress?.knowledge_point.id }"
      >
        <span class="bl">{{ entry.knowledge_point.name }}</span>
        <div v-if="entry.mastery !== null" class="bar">
          <i :style="{ width: masteryPercent(entry.mastery) + '%' }"></i>
          <span class="mark"></span>
        </div>
        <div v-else class="bar empty"></div>
        <span class="bv">{{ entry.mastery !== null ? masteryPercent(entry.mastery) + '%' : '—' }}</span>
      </div>
    </template>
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
.viewbar button:disabled { cursor: default; }
.viewbar .lock { font-size: var(--meta); color: var(--text3); margin-left: 0.25rem; }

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
.barrow.learning .bl { color: var(--text); font-weight: 600; }
.barrow .bar.empty { visibility: hidden; }
</style>
