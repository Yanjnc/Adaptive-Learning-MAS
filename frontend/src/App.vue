<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getLearnerId } from './learner'

interface Question {
  id: string
  knowledge_point: { id: string; name: string }
  stem: string
}

interface Feedback {
  correct: boolean
}

const learnerId = getLearnerId()
const question = ref<Question | null>(null)
const answer = ref('')
const feedback = ref<Feedback | null>(null)
const error = ref('')
const feedbackTitle = computed(() => (feedback.value?.correct ? '答对啦！' : '再想想看'))
const feedbackType = computed(() => (feedback.value?.correct ? 'success' : 'warning'))

onMounted(async () => {
  try {
    const response = await fetch('/api/question', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载题目失败（${response.status}）`)
    question.value = (await response.json()) as Question
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '加载题目失败'
  }
})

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
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '提交失败'
  }
}
</script>

<template>
  <main class="page">
    <el-card class="practice">
      <template #header>
        <div class="header">
          <span>数学练习</span>
          <span v-if="question" class="knowledge-point">
            {{ question.knowledge_point.name }}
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
  </main>
</template>

<style scoped>
.page {
  display: flex;
  justify-content: center;
  padding: 48px 16px;
}

.practice {
  width: min(560px, 100%);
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

.error {
  color: #f56c6c;
}

.loading {
  color: #909399;
}
</style>
