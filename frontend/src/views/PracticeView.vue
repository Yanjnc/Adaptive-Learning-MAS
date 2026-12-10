<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import {
  SolutionError,
  TutorStreamError,
  fetchProgress,
  fetchSolution,
  masteryPercent,
  streamTutorReply,
  type Difficulty,
  type KnowledgePoint,
  type MasteryEntry,
  type Progress,
} from '../api'
import { getLearnerId } from '../learner'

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
  /** 答对时随判分一起下发的完整解题步骤；答错时后端省略该字段，未点「看步骤」前不泄露。 */
  solution?: string | null
}

type TutorRole = 'learner' | 'tutor'

interface TutorMessage {
  role: TutorRole
  text: string
  degraded: boolean
  created_at: string
}

/**
 * 刚提交那一题的快照：反馈详情块显示题面与学习者自己的作答，`id` 供答错后
 * 「看步骤」按题取回。这里不存正确答案——解题步骤另起一块，答对随判分直接
 * 展开、答错点击「看步骤」才取回。
 */
interface LastAnswered {
  id: string
  stem: string
  answer: string
  pointName: string
  difficulty: string
  correct: boolean
}

const emit = defineEmits<{ navigate: [view: 'analytics'] }>()

/**
 * 沉浸模式（#13 D3）：父级按 URL 的 `?immersive=1` 传进来，本页只做两件事——
 * 收起「例题讲解」与「看板摘要」两块。题面、作答、反馈、Tutor 对话一律照旧，
 * 因为录屏要证明的是答题链路真的在用，不是只截一张好看的图。
 */
const props = withDefaults(defineProps<{ immersive?: boolean }>(), { immersive: false })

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

/**
 * 升级前存下的旧题没有解题步骤（`generated_questions.solution` 为空串）：答对了
 * 也讲不了步骤，就如实说明，不假装有一份讲解。下一道新题会带步骤。
 */
const OLD_QUESTION_NOTE = '这道题是升级前存下的，没有留下解题步骤；下一道新题会带步骤。'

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
/** 当前展示的解题步骤：答对时随判分直接填入；答错时为空，点「看步骤」才取回。 */
const revealedSolution = ref('')
/** 答对了但后端没有步骤（升级前的旧缓存题）：显示一条如实说明，而不是空白。 */
const solutionMissing = ref(false)
const solutionBusy = ref(false)
const solutionError = ref('')
const error = ref('')
const progressError = ref('')
const tutorMessages = ref<TutorMessage[]>([])
/**
 * 右栏这段对话属于哪道题（null = 当前题）。答错后 Tutor 讲的是刚答错的那道，
 * 而屏幕上的题已经换成下一道，所以要把题目标识单独记下来：提问与回看都带上它，
 * 否则后端会对着学习者还没做的新题答疑。
 */
const tutorQuestionId = ref<string | null>(null)
const tutorDraft = ref('')
const tutorError = ref('')
const tutorBusy = ref(false)
/** 提交中：防连点/回车把同一道题写成两条记录，判分与连对计数会因此错位。 */
const submitting = ref(false)
const tutorLog = ref<HTMLElement | null>(null)

// —— 真流式（#4）：后端逐片下发，收到一片追加一片，收尾以 done 的正文为准。 ——
/** 正在接收的这一条 Tutor 回复：渲染成历史之后的一条临时气泡，收尾后交给历史。 */
const streamingText = ref('')
/** 是否正在接收：还没收到第一片时也要有气泡和光标，否则点完发送像没反应。 */
const streaming = ref(false)
let tutorAbort: AbortController | null = null
/**
 * 第几次提问。旧请求被新请求取代时，它的收尾不能再动界面状态——否则会把新请求
 * 刚设好的「接收中」关掉，气泡停在半句话上。
 */
let latestAsk = 0

/** 中止并清空正在接收的那条回复：重拉历史或离开页面时调用。 */
function resetStreaming(): void {
  tutorAbort?.abort()
  tutorAbort = null
  streaming.value = false
  streamingText.value = ''
}

onBeforeUnmount(resetStreaming)

// —— 更早的对话按题收起（#3 关单时承诺，本票一并补）——
/**
 * 右栏默认只留最近一轮（学习者一问 + Tutor 一答），更早的折起来。
 * 「按题」的语义由后端只返回当前题的对话支撑：换题即换一段对话，收起状态也跟着复位。
 */
const earlierOpen = ref(false)
/** 收起时保留的条数：一轮问答正好两条。 */
const EARLIER_KEEP = 2
const hiddenCount = computed(() => Math.max(0, tutorMessages.value.length - EARLIER_KEEP))
const visibleMessages = computed(() =>
  tutorMessages.value
    .map((message, index) => ({ message, index }))
    .slice(earlierOpen.value ? 0 : hiddenCount.value),
)

watch(tutorQuestionId, () => {
  earlierOpen.value = false
})

const difficultyText = computed(() => {
  if (question.value === null) return ''
  return difficultyLabels[question.value.difficulty]
})

const positionText = computed(() => {
  if (progress.value === null) return '—'
  if (progress.value.completed) return '全部知识点都练完啦'
  return `已掌握 ${progress.value.mastered_points} / ${progress.value.total_points} 个知识点`
})

/**
 * 页首的任务行（spec 实现决策 14）：有指导者布置的任务就显示做到哪了，
 * 没有就是「系统规划」——孩子随时知道自己现在这道题是听谁的安排。
 */
const taskText = computed(() => {
  const task = progress.value?.task ?? null
  if (task === null) return '系统规划'
  return `${task.knowledge_point.name} ${task.answered_count} / ${task.target_count} 题`
})

const taskNote = computed(() => {
  const task = progress.value?.task ?? null
  if (task === null) return ''
  return task.guide_name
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

/** 当前知识点的掌握度条目（含先验/阈值/窗口口径，#13 D1）：看板摘要块用。 */
const currentEntry = computed<MasteryEntry | null>(() => {
  if (progress.value === null || question.value === null) return null
  return (
    progress.value.mastery.find(
      (item) => item.knowledge_point.id === question.value?.knowledge_point.id,
    ) ?? null
  )
})

/** 当前知识点的掌握度（0–1 或 null）：没练过的知识点没有估计。 */
const currentMastery = computed<number | null>(() => currentEntry.value?.mastery ?? null)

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
    progress.value = await fetchProgress(learnerId)
  } catch (caught) {
    progressError.value = caught instanceof Error ? caught.message : '加载进度失败'
  }
}

async function submitAnswer(): Promise<void> {
  // 空答案不提交：服务端会判错并降档，学习者却以为自己还没答。
  if (submitting.value || answer.value.trim() === '' || question.value === null) return
  submitting.value = true
  error.value = ''
  const submitted = answer.value
  const answered = question.value
  try {
    const response = await fetch('/api/answers', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Learner-Id': learnerId,
      },
      body: JSON.stringify({ question_id: answered.id, answer: submitted }),
    })
    // 这道题已经翻页（连点、双标签页、页面放着没刷新）：界面上的题过期了，
    // 不能假装答了——重取题目与进度，让学习者在新题上再答一次。
    if (response.status === 409) {
      error.value = '这道题已经翻页了，已为你取好新题，再答一次吧。'
      answer.value = ''
      tutorQuestionId.value = null
      await Promise.all([loadQuestion(), loadProgress()])
      await loadTutorHistory()
      return
    }
    if (!response.ok) throw new Error(`提交失败（${response.status}）`)
    const feedback = (await response.json()) as Feedback
    // 反馈详情记的是刚提交这道题的快照；提交即取下一题，故下一题下发前先存。
    lastAnswered.value = {
      id: answered.id,
      stem: answered.stem,
      answer: submitted,
      pointName: answered.knowledge_point.name,
      difficulty: difficultyLabels[answered.difficulty],
      correct: feedback.correct,
    }
    // 答对即公布：判分响应已带步骤，直接展开；答错时清空，只留「看步骤」入口。
    // 升级前的旧缓存题没有步骤：答对了也取不到，诚实提示，不显示空白块。
    solutionError.value = ''
    revealedSolution.value = feedback.correct ? (feedback.solution ?? '') : ''
    solutionMissing.value = feedback.correct && !feedback.solution
    answer.value = ''
    exampleOpen.value = false
    // 掌握度与难度档刚被更新：取下一道题，进度视图跟着刷新。
    await Promise.all([loadQuestion(), loadProgress()])
    // 答错：右栏讲刚答错的那道题（出题位已推进，屏幕上是新题）；答对：回到当前题。
    tutorQuestionId.value = feedback.correct ? null : answered.id
    await loadTutorHistory()
    // 答错了自动请 Tutor 引导一次；答对不打扰。
    if (!feedback.correct) await askTutor('')
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '提交失败'
  } finally {
    submitting.value = false
  }
}

async function revealSolution(questionId: string): Promise<void> {
  // 只有学习者主动点「看步骤」才按题取回；未点击前反馈区不显示任何答案。
  if (solutionBusy.value) return
  solutionBusy.value = true
  solutionError.value = ''
  try {
    revealedSolution.value = await fetchSolution(learnerId, questionId)
  } catch (caught) {
    // 404 有两种语义（还没作答 / 题不存在或旧题没有步骤），后端把话说清了：
    // 优先显示响应体里的 detail，取不到才退回通用文案。
    if (caught instanceof SolutionError && caught.status === 404) {
      solutionError.value = caught.detail ?? '先自己算一算，再来看这道题的步骤吧。'
    } else {
      solutionError.value = caught instanceof Error ? caught.message : '加载解题步骤失败'
    }
  } finally {
    solutionBusy.value = false
  }
}

async function loadTutorHistory(): Promise<void> {
  try {
    const query =
      tutorQuestionId.value === null
        ? ''
        : `?question_id=${encodeURIComponent(tutorQuestionId.value)}`
    const response = await fetch(`/api/tutor${query}`, {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载对话失败（${response.status}）`)
    // 重拉会替换整段对话数组：先停掉正在接收的那条流式回复，别让它继续往新数组后面追加。
    resetStreaming()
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
  // 上一次提问还在接收就先掐掉：同一时刻右栏只该有一条在长的回复。
  resetStreaming()
  const askId = ++latestAsk
  const controller = new AbortController()
  tutorAbort = controller
  streaming.value = true
  // 学习者的话先上屏：流式期间也要看得见自己问了什么（历史收尾时会被库里的那条替换）。
  let optimistic: TutorMessage | null = null
  if (text !== '') {
    optimistic = { role: 'learner', text, degraded: false, created_at: new Date().toISOString() }
    tutorMessages.value = [...tutorMessages.value, optimistic]
  }
  try {
    const result = await streamTutorReply(
      learnerId,
      { message: text, question_id: tutorQuestionId.value },
      (delta) => {
        streamingText.value += delta
        void scrollTutorToBottom()
      },
      controller.signal,
    )
    // 以 done 的正文为准：中途泄题时后端已把整段换成兜底提示，之前的片段要丢掉。
    streamingText.value = result.text
    streaming.value = false
    // 收尾后重拉历史：库里的那条才是权威（含 degraded 与时间戳），也顺带覆盖幂等路径。
    await loadTutorHistory()
  } catch (caught) {
    // 自己主动掐掉的（换题、重拉历史、离开页面）不算失败，别弹红字。
    if (caught instanceof DOMException && caught.name === 'AbortError') return
    // 这一问没送达：把乐观上屏的那条撤掉，别让界面留着一条库里没有的话。
    if (optimistic !== null) {
      tutorMessages.value = tutorMessages.value.filter((entry) => entry !== optimistic)
    }
    // 题目找不到了（换了库或 ID 失效）：说清原因，别让它冒充成一次普通的提问失败。
    if (caught instanceof TutorStreamError && caught.status === 404) {
      tutorError.value = '这道题已经找不到了，刷新页面就能继续就当前题提问。'
      return
    }
    tutorError.value = caught instanceof Error ? caught.message : '提问失败'
  } finally {
    // 只有仍是最新那次提问才收尾，避免被取代的旧请求把新请求的「接收中」关掉。
    if (askId === latestAsk) {
      streaming.value = false
      tutorBusy.value = false
    }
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
      <div class="prop">
        <span class="pk">任务</span>
        <span class="pv">
          <b v-if="taskNote">{{ taskText }}</b><span v-else>{{ taskText }}</span>
          <span v-if="taskNote" class="tiny">　{{ taskNote }}布置</span>
        </span>
      </div>
    </div>

    <div class="layout2">
      <div class="col-main">
        <!-- 折叠用原生 <details> 而非 ADR-0002 原定的 Vue transition：开合与键盘语义浏览器内建，可访问性更好。 -->
        <details
          v-if="!props.immersive && exampleReady && (example || exampleMissing)"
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
            <button
              v-if="!lastAnswered.correct && revealedSolution === ''"
              class="link-btn reveal-btn"
              type="button"
              :disabled="solutionBusy"
              @click="revealSolution(lastAnswered.id)"
            >
              {{ solutionBusy ? '正在取解题步骤…' : '看解题步骤' }}
            </button>
          </div>
        </div>

        <!-- 解题步骤独立成块、放在反馈之后：答对时直接展开，答错时点击后才出现；
             与右栏 Tutor 引导分属两处，步骤不会把引导冲掉（spec 实现决策 19）。
             复用 .blk 基础件（边框、圆角、底色），只加左缘强调色作区分（ADR-0002）。 -->
        <div v-if="lastAnswered && revealedSolution !== ''" class="blk solution-block">
          <div class="blk-body">
            <p class="solution-title">🧮 解题步骤</p>
            <p class="solution-body kid">{{ revealedSolution }}</p>
          </div>
        </div>
        <p v-if="solutionMissing" class="degraded-note">{{ OLD_QUESTION_NOTE }}</p>
        <p v-if="solutionError" class="error">{{ solutionError }}</p>

        <details v-if="!props.immersive" class="blk summary-blk">
          <summary>📊 看板摘要</summary>
          <div class="blk-body">
            <template v-if="currentEntry !== null && currentMastery !== null">
              当前知识点掌握度 <b>{{ masteryPercent(currentMastery) }}%</b>（达标线 {{ masteryPercent(currentEntry.threshold) }}%）
              <!-- 必须带 .bar 基类：轨道高度、填充与达标线竖线的样式都挂在 .bar 上，只写 .summary-bar 会得到一条 0 高的空 div。 -->
              <div class="bar summary-bar">
                <i :style="{ width: masteryPercent(currentMastery) + '%' }"></i>
                <span class="mark" :style="{ left: currentEntry.threshold * 100 + '%' }"></span>
              </div>
              <button class="link-btn" type="button" @click="emit('navigate', 'analytics')">查看学习分析 →</button>
            </template>
            <p v-else class="dim">这个知识点还没练出掌握度。</p>
            <p v-if="progressError" class="error">{{ progressError }}</p>
          </div>
        </details>
      </div>

      <aside class="rail">
        <div class="rail-h">🤖 Tutor 答疑</div>
        <div ref="tutorLog" class="chat">
          <!-- 答错后右栏讲的是上一题，左边已经是新题：说清对象，免得学习者以为在讲屏幕上这道。 -->
          <p v-if="tutorQuestionId !== null && tutorQuestionId !== question?.id" class="tutor-target">
            正在讲上一题（你刚答错的那道）。
          </p>
          <p v-if="degradedVisible" class="degraded-note">{{ DEGRADED_NOTES.tutor }}</p>
          <p v-if="tutorMessages.length === 0 && !streaming" class="tutor-empty">
            算错了也没关系——答错会自动请你提问，你也可以在这里说说卡在哪一步。
          </p>
          <!-- 更早的对话默认收起：右栏只留最近一轮，翻旧话才展开（按题收起，换题即复位）。 -->
          <button
            v-if="hiddenCount > 0"
            class="link-btn earlier-btn"
            type="button"
            @click="earlierOpen = !earlierOpen"
          >
            {{ earlierOpen ? '收起更早的对话' : `展开更早的 ${hiddenCount} 条对话` }}
          </button>
          <div
            v-for="item in visibleMessages"
            :key="item.index"
            class="msg"
            :class="item.message.role === 'learner' ? 'me' : 'tutor'"
          >
            {{ item.message.text }}
          </div>
          <!-- 正在接收的这一条：收尾后由重拉的历史接替，光标只在接收期间闪。 -->
          <div v-if="streaming || streamingText !== ''" class="msg tutor">
            <span v-if="streamingText === ''" class="dim">正在想…</span>{{ streamingText }}<span v-if="streaming" class="cursor">▍</span>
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
/* 答错时的「看步骤」入口：动作而非提交，沿用 link-btn 的 ≥44px 触控高度。 */
.reveal-btn { margin-top: 0.5rem; font-size: var(--meta2); }

/* 解题步骤块：边框、圆角、底色全部复用 .blk 基础件，只留一条左缘主操作色
   区分于引导气泡（ADR-0002 要求复用同一套手写基础件）。 */
.solution-block { border-left: 3px solid var(--blue); }
.solution-title { margin: 0 0 0.375rem; font-size: var(--meta2); font-weight: 600; }
.solution-body { margin: 0; color: var(--text2); white-space: pre-wrap; line-height: 1.7; }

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
.tutor-target { color: var(--text3); font-size: var(--meta); margin: 0 0 0.375rem; }
.tutor-error { margin: 0 0.75rem; }
/* 「展开更早的对话」：展开动作而非提交，沿用 link-btn（含 ≥44px 触控高度），只压小字号。 */
.earlier-btn { align-self: flex-start; font-size: var(--meta); margin-bottom: 0.25rem; }

.chat-in { display: flex; gap: 0.5rem; padding: 0.625rem; border-top: 1px solid var(--line); }
.chat-in .inp { flex: 1; min-width: 0; }

@media (max-width: 768px) {
  .layout2 { grid-template-columns: 1fr; }
  .rail { position: static; max-height: 26.25rem; }
}
</style>
