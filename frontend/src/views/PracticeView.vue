<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

import { getLearnerId } from '../learner'

interface KnowledgePoint {
  id: string
  name: string
}

type Difficulty = 'low' | 'medium' | 'high'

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

/** 刚提交那一题的快照，供反馈详情块使用；不含答案与解题步骤（spec 实现决策 14）。 */
interface LastAnswered {
  stem: string
  answer: string
  pointName: string
  difficulty: string
  correct: boolean
}

const emit = defineEmits<{ navigate: [view: 'analytics'] }>()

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
/**
 * 例题块展开状态（spec 实现决策 14）：进入没练过的知识点默认展开，开始作答后自动收起。
 * 「练过没有」看进度里该知识点有没有掌握度估计——所以刷新页面、或从别的页面切回来，
 * 已经在作答的学习者不会又看到例题展开。
 */
const exampleOpen = ref(false)
/** 首屏的题目与进度都到位后才显示例题块：否则会先按「没练过」展开、随后又收起，闪一下。 */
const exampleReady = ref(false)
/** 已经取到例题的知识点：同一知识点不重复拉取，换点才重取。 */
let examplePointId = ''
/** 最近一次下发的知识点：用于判断「进入另一个知识点」。 */
let lastPointId = ''
const progress = ref<Progress | null>(null)
const answer = ref('')
const lastAnswered = ref<LastAnswered | null>(null)
const error = ref('')
const progressError = ref('')
const tutorMessages = ref<TutorMessage[]>([])
const tutorDraft = ref('')
const tutorError = ref('')
const tutorBusy = ref(false)
/** 提交中：防连点/回车把同一道题写成两条记录，判分与连对计数会因此错位。 */
const submitting = ref(false)
const tutorLog = ref<HTMLElement | null>(null)

// —— 前端模拟流式（spec 实现决策 13 的第一步）：拿到完整回复后逐字呈现；
// #4 落地真 SSE 后，把 askTutor 换成 EventSource 消费即可删掉这段。 ——
const stream = ref<{ index: number; shown: string } | null>(null)
let streamTimer: number | undefined

function stopStream(): void {
  if (streamTimer !== undefined) {
    window.clearInterval(streamTimer)
    streamTimer = undefined
  }
  stream.value = null
}

function animateMessage(index: number, full: string): void {
  stopStream()
  let shown = 0
  stream.value = { index, shown: '' }
  streamTimer = window.setInterval(() => {
    shown = Math.min(full.length, shown + 2)
    if (stream.value) stream.value.shown = full.slice(0, shown)
    void scrollTutorToBottom()
    if (shown >= full.length) stopStream()
  }, 28)
}

onBeforeUnmount(stopStream)

function displayedText(msg: TutorMessage, index: number): string {
  return stream.value?.index === index ? stream.value.shown : msg.text
}

function isStreaming(index: number): boolean {
  return stream.value?.index === index
}

const difficultyText = computed(() => {
  if (question.value === null) return ''
  return difficultyLabels[question.value.difficulty]
})

const positionText = computed(() => {
  if (progress.value === null) return '—'
  if (progress.value.completed) return '全部知识点都练完啦'
  return `已掌握 ${progress.value.mastered_points} / ${progress.value.total_points} 个知识点`
})

/** 学习者在这个知识点上有没有答题记录：进度里没练过的知识点没有掌握度估计。 */
function practised(pointId: string): boolean {
  const entry = progress.value?.mastery.find((item) => item.knowledge_point.id === pointId)
  return entry !== undefined && entry.mastery !== null
}

/** 进入一个知识点时例题块的默认状态：没练过的展开，练过的收起。 */
function followExampleDefault(pointId: string): void {
  exampleOpen.value = !practised(pointId)
}

/** 学习者拨了收起把手：把实际状态记下来，之后答题仍会按约定自动收起。 */
function onExampleToggle(event: Event): void {
  exampleOpen.value = (event.currentTarget as HTMLDetailsElement).open
}

/** 当前知识点的掌握度（0–1 或 null）：看板摘要块用。 */
const currentMastery = computed<number | null>(() => {
  if (progress.value === null || question.value === null) return null
  const entry = progress.value.mastery.find(
    (item) => item.knowledge_point.id === question.value?.knowledge_point.id,
  )
  return entry?.mastery ?? null
})

/** 已经有兜底回复时提示一次，避免每条降级消息都刷一句。 */
const degradedVisible = computed(() => tutorMessages.value.some((entry) => entry.degraded))

onMounted(async () => {
  // 题目与进度并行取：例题块的默认展开状态要等进度到位才定得下来。
  await Promise.all([loadQuestion(), loadProgress()])
  if (question.value !== null) followExampleDefault(question.value.knowledge_point.id)
  exampleReady.value = true
  await loadTutorHistory()
})

async function loadQuestion(): Promise<void> {
  try {
    const response = await fetch('/api/question', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载题目失败（${response.status}）`)
    const loaded = (await response.json()) as Question
    // 进入另一个知识点：例题跟着换，展开状态也按「这个点练过没有」重新定。
    if (loaded.knowledge_point.id !== lastPointId) {
      lastPointId = loaded.knowledge_point.id
      followExampleDefault(loaded.knowledge_point.id)
    }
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
  error.value = ''
  const submitted = answer.value
  const previous = question.value
  const previousPointId = previous?.knowledge_point.id
  try {
    const response = await fetch('/api/answers', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Learner-Id': learnerId,
      },
      body: JSON.stringify({ answer: submitted }),
    })
    if (!response.ok) throw new Error(`提交失败（${response.status}）`)
    const feedback = (await response.json()) as Feedback
    // 反馈详情记的是刚提交这道题的快照；提交即取下一题，故下一题下发前先存。
    if (previous !== null) {
      lastAnswered.value = {
        stem: previous.stem,
        answer: submitted,
        pointName: previous.knowledge_point.name,
        difficulty: difficultyLabels[previous.difficulty],
        correct: feedback.correct,
      }
    }
    answer.value = ''
    exampleOpen.value = false
    // 掌握度与难度档刚被更新：取下一道题，进度视图跟着刷新。
    await Promise.all([loadQuestion(), loadProgress()])
    // 换了知识点就换一段对话；同一道题则接着聊。
    if (question.value?.knowledge_point.id !== previousPointId) await loadTutorHistory()
    // 答错了自动请 Tutor 引导一次；答对不打扰。
    if (!feedback.correct) await askTutor('')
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
  const countBefore = tutorMessages.value.length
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
    // 历史里新增了 Tutor 回复就模拟流式呈现它；刷新式重拉（没有新增）不动。
    const last = tutorMessages.value[tutorMessages.value.length - 1]
    if (tutorMessages.value.length > countBefore && last && last.role === 'tutor') {
      animateMessage(tutorMessages.value.length - 1, last.text)
    }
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
  <section class="practice-page">
    <div class="props">
      <div class="prop">
        <span class="pk">当前知识点</span>
        <span class="pv"><b>{{ question?.knowledge_point.name ?? '—' }}</b></span>
      </div>
      <div class="prop">
        <span class="pk">掌握进度</span>
        <span class="pv">{{ positionText }}</span>
      </div>
      <div class="prop">
        <span class="pk">难度档</span>
        <span class="pv">{{ difficultyText || '—' }}</span>
      </div>
    </div>

    <div class="layout2">
      <div class="col-main">
        <details
          v-if="exampleReady && (example || exampleMissing)"
          class="blk"
          :open="exampleOpen"
          @toggle="onExampleToggle"
        >
          <summary>💡 例题讲解</summary>
          <div class="blk-body">
            <template v-if="example">
              <p class="example-stem kid">{{ example.stem }}</p>
              <p class="example-explanation kid">{{ example.explanation }}</p>
            </template>
            <p v-else class="dim kid">例题暂时取不到，直接做下面的题吧。</p>
          </div>
        </details>

        <div class="blk">
          <header>
            <span v-if="question" class="tag">{{ question.knowledge_point.name }}</span>
            <span v-if="question" class="tag">难度 · {{ difficultyText }}</span>
            <span v-if="question?.degraded" class="tag warn">备用题</span>
          </header>
          <div class="blk-body">
            <p v-if="error" class="error">{{ error }}</p>
            <p v-else-if="!question" class="loading">正在加载题目…</p>
            <template v-else>
              <p v-if="question.degraded" class="degraded-note">{{ DEGRADED_NOTES.question }}</p>
              <p class="q kid">{{ question.stem }}</p>
            </template>
          </div>
        </div>

        <div class="blk">
          <header>✍️ 作答</header>
          <div class="blk-body answer-row">
            <input
              v-model="answer"
              class="inp kid"
              placeholder="写下你的答案"
              :disabled="submitting || !question"
              @keyup.enter="submitAnswer"
            />
            <button
              class="btn"
              :disabled="submitting || answer.trim() === '' || !question"
              @click="submitAnswer"
            >
              提交答案
            </button>
          </div>
        </div>

        <div v-if="lastAnswered" class="callout" :class="lastAnswered.correct ? 'ok' : 'bad'" role="status">
          <span class="ci">{{ lastAnswered.correct ? '✅' : '❌' }}</span>
          <div>
            <b>{{ lastAnswered.correct ? '答对啦！' : '再想想看' }}</b>
            <span class="fb-note">　上一题：{{ lastAnswered.pointName }} · {{ lastAnswered.difficulty }}档</span>
            <details class="blk fb-detail">
              <summary>反馈详情</summary>
              <div class="blk-body kid">
                <p>上一题题面：{{ lastAnswered.stem }}</p>
                <p>我的作答：{{ lastAnswered.answer }}</p>
              </div>
            </details>
          </div>
        </div>

        <details class="blk summary-blk">
          <summary>📊 看板摘要</summary>
          <div class="blk-body">
            <template v-if="currentMastery !== null">
              当前知识点掌握度 <b>{{ masteryPercent(currentMastery) }}%</b>（达标线 80%）
              <div class="summary-bar"><i :style="{ width: masteryPercent(currentMastery) + '%' }"></i><span class="mark"></span></div>
              <button class="link-btn" type="button" @click="emit('navigate', 'analytics')">查看学习分析 →</button>
            </template>
            <p v-else class="dim">这个知识点还没练出掌握度。</p>
            <p v-if="progressError" class="error">{{ progressError }}</p>
          </div>
        </details>
      </div>

      <aside class="rail">
        <div class="rail-h">🤖 Tutor 答疑 <span class="tag warn">模拟流式</span></div>
        <div ref="tutorLog" class="chat">
          <p v-if="degradedVisible" class="degraded-note">{{ DEGRADED_NOTES.tutor }}</p>
          <p v-if="tutorMessages.length === 0" class="tutor-empty">
            算错了也没关系——答错会自动请你提问，你也可以在这里说说卡在哪一步。
          </p>
          <div
            v-for="(entry, index) in tutorMessages"
            :key="index"
            class="msg"
            :class="entry.role === 'learner' ? 'me' : 'tutor'"
          >
            {{ displayedText(entry, index) }}<span v-if="isStreaming(index)" class="cursor">▍</span>
          </div>
        </div>
        <p v-if="tutorError" class="error tutor-error">{{ tutorError }}</p>
        <div class="chat-in">
          <input
            v-model="tutorDraft"
            class="inp"
            placeholder="说说你卡在哪一步"
            :disabled="tutorBusy"
            @keyup.enter="sendTutorMessage"
          />
          <button
            class="btn ghost"
            :disabled="tutorBusy || tutorDraft.trim() === ''"
            @click="sendTutorMessage"
          >
            发送
          </button>
        </div>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.props {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(14.5rem, 1fr));
  gap: 0.125rem 1.75rem;
  border-bottom: 1px solid var(--line);
  padding: 0.625rem 0 0.75rem;
  margin-bottom: 0.875rem;
}

.prop {
  display: flex;
  gap: 0.625rem;
  font-size: var(--meta2);
  align-items: baseline;
  padding: 0.125rem 0;
}

.pk { color: var(--text3); min-width: 4.875rem; flex: none; font-size: var(--meta); }
.pv b { font-weight: 600; }

.layout2 {
  display: grid;
  grid-template-columns: 1fr 21.25rem;
  gap: 1.25rem;
  align-items: start;
}

.example-stem { margin: 0.5rem 0; }
.example-explanation { color: var(--text2); margin: 0; white-space: pre-wrap; line-height: 1.7; }

.answer-row { display: flex; gap: 0.625rem; }
.answer-row .inp { width: 11.25rem; }

.fb-note { font-size: var(--meta); font-weight: 400; }
.fb-detail { margin: 0.625rem 0 0; }
.fb-detail > summary { font-size: var(--meta2); }

.summary-bar { max-width: 21.25rem; display: block; margin: 0.5rem 0 0.75rem; }

.rail {
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  display: flex;
  flex-direction: column;
  max-height: 40rem;
  position: sticky;
  top: 4rem;
}

.rail-h {
  padding: 0.625rem 0.875rem;
  border-bottom: 1px solid var(--line);
  font-weight: 600;
  font-size: var(--meta2);
  display: flex;
  gap: 0.5rem;
  align-items: center;
}

.chat { padding: 0.75rem; overflow-y: auto; flex: 1; display: flex; flex-direction: column; }

.msg {
  max-width: 88%;
  padding: 0.5rem 0.75rem;
  border-radius: var(--r-lg);
  margin: 0.3125rem 0;
  font-size: var(--kid);
  white-space: pre-wrap;
  word-break: break-word;
}

.msg.me { background: var(--hover); align-self: flex-end; }
.msg.tutor { background: var(--tip-bg); color: var(--tip-t); align-self: flex-start; }
.cursor { animation: blink 1s steps(1) infinite; }

@keyframes blink {
  50% { opacity: 0; }
}

.tutor-empty { color: var(--text3); font-size: var(--meta2); margin: 0.5rem 0; }
.tutor-error { margin: 0 0.75rem; }

.chat-in { display: flex; gap: 0.5rem; padding: 0.625rem; border-top: 1px solid var(--line); }
.chat-in .inp { flex: 1; min-width: 0; }

@media (max-width: 768px) {
  .layout2 { grid-template-columns: 1fr; }
  .rail { position: static; max-height: 26.25rem; }
}
</style>
