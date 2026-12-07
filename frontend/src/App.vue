<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getLearnerId } from './learner'

interface KnowledgePoint {
  id: string
  name: string
}

interface Question {
  id: string
  knowledge_point: KnowledgePoint
  stem: string
  difficulty: Difficulty
}

type Difficulty = 'low' | 'medium' | 'high'

interface Feedback {
  correct: boolean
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

const difficultyLabels: Record<Difficulty, string> = {
  low: '低',
  medium: '中',
  high: '高',
}

const learnerId = getLearnerId()
const question = ref<Question | null>(null)
const progress = ref<Progress | null>(null)
const answer = ref('')
const feedback = ref<Feedback | null>(null)
const error = ref('')
const progressError = ref('')
const feedbackTitle = computed(() => (feedback.value?.correct ? '答对啦！' : '再想想看'))
const feedbackType = computed(() => (feedback.value?.correct ? 'success' : 'warning'))
const difficultyText = computed(() => {
  if (question.value === null) return ''
  return `难度：${difficultyLabels[question.value.difficulty]}`
})
const positionText = computed(() => {
  if (progress.value === null) return ''
  if (progress.value.completed) return '全部知识点都练完啦'
  const point = progress.value.knowledge_point
  return `正在学：${point.name}（已掌握 ${progress.value.mastered_points} / ${progress.value.total_points} 个）`
})

onMounted(async () => {
  await loadQuestion()
  await loadProgress()
})

async function loadQuestion(): Promise<void> {
  try {
    const response = await fetch('/api/question', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载题目失败（${response.status}）`)
    question.value = (await response.json()) as Question
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '加载题目失败'
  }
}

async function loadProgress(): Promise<void> {
  try {
    const response = await fetch('/api/progress', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载进度失败（${response.status}）`)
    progress.value = (await response.json()) as Progress
  } catch (caught) {
    progressError.value = caught instanceof Error ? caught.message : '加载进度失败'
  }
}

async function submitAnswer(): Promise<void> {
  feedback.value = null
  error.value = ''
  try {
    const response = await fetch('/api/answers', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Learner-Id': learnerId,
      },
      body: JSON.stringify({ answer: answer.value }),
    })
    if (!response.ok) throw new Error(`提交失败（${response.status}）`)
    feedback.value = (await response.json()) as Feedback
    answer.value = ''
    // 掌握度与难度档刚被更新：取下一道题，进度视图跟着刷新。
    await Promise.all([loadQuestion(), loadProgress()])
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '提交失败'
  }
}

function masteryPercent(mastery: number): number {
  return Math.round(mastery * 100)
}
</script>

<template>
  <main class="page">
    <el-card class="practice">
      <template #header>
        <div class="header">
          <span>数学练习</span>
          <span v-if="question" class="knowledge-point">
            {{ question.knowledge_point.name }} · {{ difficultyText }}
          </span>
        </div>
      </template>

      <p v-if="error" class="error">{{ error }}</p>
      <p v-else-if="!question" class="loading">正在加载题目…</p>

      <template v-else-if="question">
        <p class="stem">{{ question.stem }}</p>
        <div class="answer-row">
          <el-input
            v-model="answer"
            size="large"
            placeholder="输入你的答案"
            @keyup.enter="submitAnswer"
          />
          <el-button type="primary" size="large" @click="submitAnswer">
            提交答案
          </el-button>
        </div>
        <el-alert
          v-if="feedback"
          class="feedback"
          :title="feedbackTitle"
          :type="feedbackType"
          show-icon
        />
      </template>
    </el-card>

    <el-card class="progress-card">
      <template #header><span>我的进度</span></template>

      <p v-if="progressError" class="error">{{ progressError }}</p>
      <p v-else-if="!progress" class="loading">正在加载进度…</p>

      <template v-else>
        <p class="position">{{ positionText }}</p>
        <div
          v-for="entry in progress.mastery"
          :key="entry.knowledge_point.id"
          class="mastery-row"
        >
          <span class="mastery-name">{{ entry.knowledge_point.name }}</span>
          <el-progress
            v-if="entry.mastery !== null"
            class="mastery-bar"
            :percentage="masteryPercent(entry.mastery)"
          />
          <span v-else class="mastery-empty">还没练过</span>
        </div>
      </template>
    </el-card>
  </main>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 16px;
}

.practice,
.progress-card {
  width: min(560px, 100%);
}

.progress-card {
  margin-top: 20px;
}

.header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.knowledge-point {
  color: #909399;
  font-size: 14px;
}

.stem {
  font-size: 28px;
  text-align: center;
  margin: 24px 0 32px;
}

.answer-row {
  display: flex;
  gap: 12px;
}

.feedback {
  margin-top: 20px;
}

.position {
  color: #606266;
  margin: 0 0 12px;
}

.mastery-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.mastery-name {
  flex: 0 0 130px;
  color: #303133;
  font-size: 14px;
}

.mastery-bar {
  flex: 1;
}

.mastery-empty {
  color: #909399;
  font-size: 13px;
}

.error {
  color: #f56c6c;
}

.loading {
  color: #909399;
}
</style>
