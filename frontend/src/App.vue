<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'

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
  /** 这道题是否出自降级路径（LLM 不可用时的例题变形）；true 时界面统一提示备用题。 */
  degraded: boolean
}

interface Example {
  knowledge_point: KnowledgePoint
  stem: string
  explanation: string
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

type TutorRole = 'learner' | 'tutor'

interface TutorMessage {
  role: TutorRole
  text: string
  degraded: boolean
  created_at: string
}

const difficultyLabels: Record<Difficulty, string> = {
  low: '低',
  medium: '中',
  high: '高',
}

/**
 * 兜底提示的统一文案：出题降级与答疑降级共用一套呈现（同一处常量、同一套样式、
 * 同一语气），只分别说清是哪一端暂时连不上。改动降级措辞只改这里。
 */
const DEGRADED_NOTES = {
  question: 'AI 出题暂时连不上，先给你一道例题变式，练习照常继续。',
  tutor: 'AI 讲解暂时连不上，先给你一条备用提示。',
} as const

const learnerId = getLearnerId()
const question = ref<Question | null>(null)
const example = ref<Example | null>(null)
/** 例题只是练习前的辅助：取不到就安静提示，绝不挡住练习。 */
const exampleMissing = ref(false)
/** 已经取到例题的知识点：同一知识点不重复拉取，换点才重取。 */
let examplePointId = ''
const progress = ref<Progress | null>(null)
const answer = ref('')
const feedback = ref<Feedback | null>(null)
const error = ref('')
const progressError = ref('')
const tutorMessages = ref<TutorMessage[]>([])
const tutorDraft = ref('')
const tutorError = ref('')
const tutorBusy = ref(false)
/** 提交中：防连点/回车把同一道题写成两条记录，判分与连对计数会因此错位。 */
const submitting = ref(false)
const tutorLog = ref<HTMLElement | null>(null)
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
/** 已经有兜底回复时提示一次，避免每条降级消息都刷一句。 */
const degradedVisible = computed(() => tutorMessages.value.some((entry) => entry.degraded))

onMounted(async () => {
  await loadQuestion()
  await loadProgress()
  await loadTutorHistory()
})

async function loadQuestion(): Promise<void> {
  try {
    const response = await fetch('/api/question', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载题目失败（${response.status}）`)
    const loaded = (await response.json()) as Question
    question.value = loaded
    error.value = ''
    // 题目换了知识点（答对推进/答错降档换点）例题要跟着换；同点只拉一次。
    await loadExample(loaded.knowledge_point.id)
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '加载题目失败'
  }
}

/** 取当前知识点的例题讲解；失败保持安静，不影响练习。 */
async function loadExample(pointId: string): Promise<void> {
  if (pointId === examplePointId) return
  example.value = null
  exampleMissing.value = false
  try {
    const response = await fetch('/api/example', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载例题失败（${response.status}）`)
    const loaded = (await response.json()) as Example
    // 请求途中可能已换点：只认仍在练的那个知识点的例题。
    if (question.value?.knowledge_point.id !== pointId) return
    example.value = loaded
    examplePointId = pointId
  } catch {
    if (question.value?.knowledge_point.id === pointId) exampleMissing.value = true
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
  // 空答案不提交：服务端会判错并降档，学习者却以为自己还没答。
  if (submitting.value || answer.value.trim() === '') return
  submitting.value = true
  feedback.value = null
  error.value = ''
  const previousQuestionId = question.value?.id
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
    // 题目变了（答对推进或答错降档换题）就换一段对话；同一道题则接着聊。
    if (question.value?.id !== previousQuestionId) await loadTutorHistory()
    // 答错了自动请 Tutor 引导一次；答对不打扰。
    if (!feedback.value.correct) await askTutor('')
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '提交失败'
  } finally {
    submitting.value = false
  }
}

async function loadTutorHistory(): Promise<void> {
  try {
    const response = await fetch('/api/tutor', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载对话失败（${response.status}）`)
    tutorMessages.value = (await response.json()) as TutorMessage[]
    tutorError.value = ''
    await scrollTutorToBottom()
  } catch (caught) {
    tutorError.value = caught instanceof Error ? caught.message : '加载对话失败'
  }
}

async function askTutor(message: string): Promise<void> {
  const text = message.trim()
  tutorError.value = ''
  tutorBusy.value = true
  try {
    const response = await fetch('/api/tutor', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Learner-Id': learnerId,
      },
      body: JSON.stringify({ message: text }),
    })
    if (!response.ok) throw new Error(`提问失败（${response.status}）`)
    // 空消息进入是幂等的：重拉历史比本地追加更可靠，也不会重复自动提示。
    await loadTutorHistory()
  } catch (caught) {
    tutorError.value = caught instanceof Error ? caught.message : '提问失败'
  } finally {
    tutorBusy.value = false
  }
}

async function sendTutorMessage(): Promise<void> {
  if (tutorBusy.value || tutorDraft.value.trim() === '') return
  const message = tutorDraft.value
  tutorDraft.value = ''
  await askTutor(message)
}

async function scrollTutorToBottom(): Promise<void> {
  await nextTick()
  const log = tutorLog.value
  if (log !== null) log.scrollTop = log.scrollHeight
}

function masteryPercent(mastery: number): number {
  return Math.round(mastery * 100)
}
</script>

<template>
  <main class="page">
    <el-card v-if="example || exampleMissing" class="example-card">
      <template #header>
        <div class="header">
          <span>练习前先看例题</span>
          <span v-if="example" class="knowledge-point">{{ example.knowledge_point.name }}</span>
        </div>
      </template>

      <template v-if="example">
        <p class="example-stem">{{ example.stem }}</p>
        <p class="example-explanation">{{ example.explanation }}</p>
      </template>
      <p v-else class="example-missing">例题暂时取不到，直接做下面的题吧。</p>
    </el-card>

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
        <p v-if="question.degraded" class="degraded-note">{{ DEGRADED_NOTES.question }}</p>
        <p class="stem">{{ question.stem }}</p>
        <div class="answer-row">
          <el-input
            v-model="answer"
            size="large"
            placeholder="输入你的答案"
            @keyup.enter="submitAnswer"
          />
          <el-button
            type="primary"
            size="large"
            :loading="submitting"
            :disabled="submitting || answer.trim() === ''"
            @click="submitAnswer"
          >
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

    <el-card v-if="question" class="tutor-card">
      <template #header>
        <div class="header">
          <span>Tutor 小助手 — 引导你想出答案，不直接告诉你</span>
        </div>
      </template>

      <p v-if="degradedVisible" class="degraded-note">{{ DEGRADED_NOTES.tutor }}</p>

      <div ref="tutorLog" class="tutor-log">
        <p v-if="tutorMessages.length === 0" class="tutor-empty">
          算错了也没关系——答错会自动请你提问，你也可以在这里说说卡在哪一步。
        </p>
        <div
          v-for="(entry, index) in tutorMessages"
          :key="index"
          class="bubble-row"
          :class="entry.role"
        >
          <span class="bubble" :class="entry.role">{{ entry.text }}</span>
        </div>
      </div>

      <p v-if="tutorError" class="error">{{ tutorError }}</p>

      <div class="tutor-input-row">
        <el-input
          v-model="tutorDraft"
          size="large"
          placeholder="说说你卡在哪一步"
          :disabled="tutorBusy"
          @keyup.enter="sendTutorMessage"
        />
        <el-button
          type="primary"
          size="large"
          plain
          :loading="tutorBusy"
          @click="sendTutorMessage"
        >
          发送
        </el-button>
      </div>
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

.example-card,
.practice,
.tutor-card,
.progress-card {
  width: min(560px, 100%);
}

.practice,
.tutor-card,
.progress-card {
  margin-top: 20px;
}

.example-stem {
  font-size: 24px;
  text-align: center;
  margin: 8px 0 16px;
}

.example-explanation {
  color: #606266;
  line-height: 1.7;
  margin: 0;
  white-space: pre-wrap;
}

.example-missing {
  color: #909399;
  margin: 0;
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

.degraded-note {
  margin: 0 0 4px;
  padding: 8px 12px;
  border-radius: 6px;
  background: #fdf6ec;
  color: #b88230;
  font-size: 13px;
}

.tutor-log {
  max-height: 280px;
  overflow-y: auto;
  padding: 8px 0 4px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tutor-empty {
  margin: 8px 0;
  color: #909399;
  font-size: 13px;
}

.bubble-row {
  display: flex;
}

.bubble-row.learner {
  justify-content: flex-end;
}

.bubble {
  display: inline-block;
  max-width: 85%;
  padding: 10px 14px;
  border-radius: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.bubble.tutor {
  background: #f4f4f5;
  color: #303133;
  border-top-left-radius: 2px;
}

.bubble.learner {
  background: #ecf5ff;
  color: #1d3a5f;
  border-top-right-radius: 2px;
}

.tutor-input-row {
  display: flex;
  gap: 12px;
  margin-top: 12px;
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
