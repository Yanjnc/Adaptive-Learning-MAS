<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { fetchProgress, masteryPercent, type Progress } from '../api'
import { getLearnerId } from '../learner'

const learnerId = getLearnerId()
const progress = ref<Progress | null>(null)
const error = ref('')

onMounted(async () => {
  try {
    progress.value = await fetchProgress(learnerId)
    error.value = ''
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '加载进度失败'
  }
})

const headerLine = computed(() => {
  if (progress.value === null) return ''
  const p = progress.value
  // 达标线权威值在后端 config，随每条掌握度下发（#13）：全图共用一份，取第一条。
  const threshold = p.mastery[0]?.threshold
  const suffix = threshold === undefined ? '' : ` · 达标线 ${masteryPercent(threshold)}%`
  return `已掌握 ${p.mastered_points} / ${p.total_points} 个知识点 · 正在学：${p.knowledge_point.name}${suffix}`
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
          <span class="mark" :style="{ left: entry.threshold * 100 + '%' }"></span>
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
