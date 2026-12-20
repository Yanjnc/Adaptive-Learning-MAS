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
import { ICON_PATHS } from '../icons'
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

type Phase = 'loading' | 'ready' | 'submitting' | 'correct' | 'wrong'

/**
 * 刚提交那一题的快照：题面、作答、题号与所属知识点都留在这里，直到学习者主动
 * 「继续下一题」。答对反馈直接展示随判分下发的步骤；答错时步骤另取，且 Tutor
 * 面板始终指向这道刚答过的题，不随后台出题位推进而串题。
 */
interface AnsweredQuestion {
  id: string
  number: number
  stem: string
  answer: string
  pointName: string
  difficulty: Difficulty
  correct: boolean
  solution: string | null
}

const emit = defineEmits<{ navigate: [view: 'analytics' | 'tasks'] }>()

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
const phase = ref<Phase>('loading')
const questionNumber = ref(1)
let loadedQuestionId = ''
let questionSeq = 0
const example = ref<Example | null>(null)
/** 例题只是练习前的辅助：取不到就安静提示，绝不挡住练习。 */
const exampleMissing = ref(false)
/**
 * 例题块展开状态：进入没练过的知识点默认展开，开始作答后自动收起。
 * 「练过没有」看进度里该知识点有没有掌握度估计——所以刷新页面、或从别的页面切回来，
 * 已经在作答的学习者不会又看到例题展开。
 */
const exampleOpen = ref(false)
/** 首屏的题目与进度都到位后才显示例题入口：否则会先按「没练过」展开、随后又收起，闪一下。 */
const exampleReady = ref(false)
/** 已经取到例题的知识点：同一知识点不重复拉取，换点才重取。 */
let examplePointId = ''
/** 最近一次下发的知识点：用于判断「进入另一个知识点」。 */
let lastPointId = ''
/** 已经按进度定过默认展开状态的知识点。 */
let exampleDefaultPointId = ''
const progress = ref<Progress | null>(null)
const answer = ref('')
const lastAnswered = ref<AnsweredQuestion | null>(null)
/** 当前展示的解题步骤：答对时随判分直接填入；答错时为空，点「看步骤」才取回。 */
const revealedSolution = ref('')
/** 答对了但后端没有步骤（升级前的旧缓存题）：显示一条如实说明，而不是空白。 */
const solutionMissing = ref(false)
const solutionBusy = ref(false)
const solutionError = ref('')
const loadError = ref('')
const submitError = ref('')
const progressError = ref('')
const tutorMessages = ref<TutorMessage[]>([])
/**
 * 右栏这段对话属于哪道题（null = 当前题）。提交后出题位已推进，但页面仍保留
 * 刚答的题：Tutor 必须带着刚答的 question_id 提问与回看，不能对着后台新题答疑。
 */
const tutorQuestionId = ref<string | null>(null)
const tutorDraft = ref('')
const tutorError = ref('')
const tutorBusy = ref(false)
/** 最近一次失败的提问：显示「重新提问」入口，重试时沿用原来的题目标识。 */
const tutorFailedAsk = ref<{ message: string; questionId: string | null } | null>(null)
/** 读屏状态通知：只在开始、首次收到片段、完成或失败时更新，不随每个片段播报。 */
const tutorAnnouncement = ref('')
const tutorLog = ref<HTMLElement | null>(null)
const feedbackEl = ref<HTMLElement | null>(null)
const answerInput = ref<HTMLInputElement | null>(null)
const tutorInput = ref<HTMLInputElement | null>(null)
const tutorPanel = ref<HTMLElement | null>(null)
const tutorBackBtn = ref<HTMLButtonElement | null>(null)
const tutorTriggerEl = ref<HTMLButtonElement | null>(null)

// —— 真流式（#4）：后端逐片下发，收到一片追加一片，收尾以 done 的正文为准。 ——
/** 正在接收的这一条 Tutor 回复：渲染成历史之后的一条临时气泡，收尾后交给历史。 */
const streamingText = ref('')
/** 是否正在接收：还没收到第一片时也要有气泡和光标，否则点完发送像没反应。 */
const streaming = ref(false)
let tutorAbort: AbortController | null = null
/**
 * 第几次提问。旧请求被新请求取代或换题取消时，它的收尾不能再动界面状态——否则
 * 会把新请求刚设好的「接收中」关掉，气泡停在半句话上。
 */
let latestAsk = 0
/** 对话历史请求序号：换题或重拉历史后，旧请求的结果不能再覆盖新题的对话。 */
let latestHistory = 0
/** 解题步骤请求序号：换题后旧题迟到的步骤不能显示在新题反馈里。 */
let latestSolution = 0

const submitting = computed(() => phase.value === 'submitting')
const isAnswered = computed(() => phase.value === 'correct' || phase.value === 'wrong')

/** 中止并清空正在接收的那条回复：重拉历史或离开页面时调用。 */
function resetStreaming(): void {
  tutorAbort?.abort()
  tutorAbort = null
  streaming.value = false
  streamingText.value = ''
}

/** 换题/离开时取消 Tutor 请求：递增序号，旧请求的收尾不再改动界面。 */
function cancelTutorRequest(): void {
  latestAsk += 1
  latestHistory += 1
  resetStreaming()
  tutorBusy.value = false
  tutorError.value = ''
  tutorFailedAsk.value = null
}

// —— 更早的对话按题收起（#3 关单时承诺）——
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

// —— 手机 Tutor 底部面板（方案 A）：从练习区就近打开，可返回练习 ——
const narrow = ref(false)
const mobileTutorOpen = ref(false)
let narrowQuery: MediaQueryList | null = null

watch(mobileTutorOpen, (open) => {
  document.body.classList.toggle('tutor-sheet-open', open)
})

onBeforeUnmount(() => {
  cancelTutorRequest()
  document.body.classList.remove('tutor-sheet-open')
  document.removeEventListener('keydown', onTutorKeyDown)
  narrowQuery?.removeEventListener('change', onNarrowChange)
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
 * 页首的任务行：有指导者布置的任务就显示做到哪了，没有就是「系统规划」——
 * 孩子随时知道自己现在这道题是听谁的安排。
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

/** Tutor 面板标题里的题号与题面：答完题后固定指向刚答的那道，直到主动继续。 */
const tutorTargetQuestion = computed<{ number: number; stem: string } | null>(() => {
  if (tutorQuestionId.value !== null && lastAnswered.value?.id === tutorQuestionId.value) {
    return { number: lastAnswered.value.number, stem: lastAnswered.value.stem }
  }
  if (
    question.value !== null &&
    (tutorQuestionId.value === null || tutorQuestionId.value === question.value.id)
  ) {
    return { number: questionNumber.value, stem: question.value.stem }
  }
  return null
})

onMounted(async () => {
  narrowQuery = window.matchMedia('(max-width: 880px)')
  narrow.value = narrowQuery.matches
  narrowQuery.addEventListener('change', onNarrowChange)
  document.addEventListener('keydown', onTutorKeyDown)
  await loadNextQuestion()
})

function onNarrowChange(event: MediaQueryListEvent): void {
  narrow.value = event.matches
  if (!event.matches && mobileTutorOpen.value) void closeMobileTutor(false)
}

function onTutorKeyDown(event: KeyboardEvent): void {
  if (!mobileTutorOpen.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    void closeMobileTutor()
    return
  }
  if (event.key !== 'Tab') return
  const panel = tutorPanel.value
  if (panel === null) return
  const focusables = Array.from(
    panel.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((element) => element.offsetParent !== null)
  if (focusables.length === 0) return
  const first = focusables[0]
  const last = focusables[focusables.length - 1]
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

/** 记住题号：同一道题重试不改号，换到新题才 +1。 */
function rememberQuestionNumber(id: string): number {
  if (id !== loadedQuestionId) {
    loadedQuestionId = id
    questionSeq += 1
  }
  return questionSeq
}

async function fetchQuestion(): Promise<void> {
  try {
    const response = await fetch('/api/question', {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载题目失败（${response.status}）`)
    const loaded = (await response.json()) as Question
    if (loaded.knowledge_point.id !== lastPointId) {
      lastPointId = loaded.knowledge_point.id
    }
    question.value = loaded
    questionNumber.value = rememberQuestionNumber(loaded.id)
    loadError.value = ''
    // 题目换了知识点（答对推进/答错降档换点）例题要跟着换；同点只拉一次。
    await loadExample(loaded.knowledge_point.id)
  } catch (caught) {
    question.value = null
    loadError.value = caught instanceof Error ? caught.message : '加载题目失败'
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
    progressError.value = ''
  } catch (caught) {
    progressError.value = caught instanceof Error ? caught.message : '加载进度失败'
  }
}

/** 取下一道题（首屏、继续下一题、过期重取共用）：先清掉上一题的反馈与对话。 */
async function loadNextQuestion(options: { focusAnswer?: boolean } = {}): Promise<void> {
  cancelTutorRequest()
  phase.value = 'loading'
  question.value = null
  lastAnswered.value = null
  answer.value = ''
  revealedSolution.value = ''
  solutionMissing.value = false
  solutionBusy.value = false
  latestSolution += 1
  solutionError.value = ''
  submitError.value = ''
  loadError.value = ''
  tutorQuestionId.value = null
  tutorError.value = ''
  tutorMessages.value = []
  earlierOpen.value = false
  await Promise.all([fetchQuestion(), loadProgress()])
  exampleReady.value = true
  if (question.value !== null) {
    if (lastPointId !== exampleDefaultPointId) {
      followExampleDefault(lastPointId)
      exampleDefaultPointId = lastPointId
    }
    phase.value = 'ready'
    if (options.focusAnswer === true) {
      await nextTick()
      answerInput.value?.focus()
    }
    await loadTutorHistory()
  }
}

async function retryLoad(): Promise<void> {
  if (phase.value !== 'loading') return
  await loadNextQuestion()
}

function toggleExample(): void {
  exampleOpen.value = !exampleOpen.value
}

async function submitAnswer(): Promise<void> {
  // 空答案不提交；提交中、已判分或取题失败时也不重复判分。
  if (phase.value !== 'ready' || answer.value.trim() === '' || question.value === null) return
  const answered = question.value
  const submitted = answer.value.trim()
  phase.value = 'submitting'
  submitError.value = ''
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
    // 不能把旧答案提交到新题——清掉答案，重取题目与进度后再答一次。
    if (response.status === 409) {
      answer.value = ''
      await loadNextQuestion({ focusAnswer: true })
      submitError.value = '这道题已经翻页了，已为你取好新题，再答一次吧。'
      return
    }
    if (!response.ok) throw new Error(`提交失败（${response.status}）`)
    const feedback = (await response.json()) as Feedback
    lastAnswered.value = {
      id: answered.id,
      number: questionNumber.value,
      stem: answered.stem,
      answer: submitted,
      pointName: answered.knowledge_point.name,
      difficulty: answered.difficulty,
      correct: feedback.correct,
      solution: feedback.correct ? (feedback.solution ?? null) : null,
    }
    // 答对即公布：判分响应已带步骤，直接展开；答错时清空，只留「看步骤」入口。
    // 升级前的旧缓存题没有步骤：答对了也取不到，诚实提示，不显示空白块。
    solutionError.value = ''
    revealedSolution.value = feedback.correct ? (feedback.solution ?? '') : ''
    solutionMissing.value = feedback.correct && !feedback.solution
    exampleOpen.value = false
    phase.value = feedback.correct ? 'correct' : 'wrong'
    // 后台出题位已推进，但页面仍保留刚答的题：Tutor 对准这道题，避免串题。
    cancelTutorRequest()
    tutorQuestionId.value = answered.id
    await loadTutorHistory()
    // 等待历史期间学习者可能已经点了「继续下一题」：旧题的反馈与自动引导都不能再动新题。
    if (lastAnswered.value?.id !== answered.id) return
    if (phase.value !== 'correct' && phase.value !== 'wrong') return
    await focusFeedback()
    // 答错自动请 Tutor 引导一次；答对不打扰。
    if (!feedback.correct) void askTutor('')
  } catch (caught) {
    // 提交失败：答案保留，回到可继续操作的状态，允许重新提交。
    submitError.value = caught instanceof Error ? caught.message : '提交失败'
    phase.value = 'ready'
  } finally {
    if (phase.value === 'submitting') phase.value = 'ready'
  }
}

async function focusFeedback(): Promise<void> {
  await nextTick()
  feedbackEl.value?.focus()
}

async function continueToNext(): Promise<void> {
  if (!isAnswered.value) return
  await loadNextQuestion({ focusAnswer: true })
}

async function toggleSolution(questionId: string): Promise<void> {
  if (revealedSolution.value !== '') {
    revealedSolution.value = ''
    solutionError.value = ''
    return
  }
  // 只有学习者主动点「看步骤」才按题取回；未点击前反馈区不显示任何答案。
  if (solutionBusy.value) return
  solutionBusy.value = true
  solutionError.value = ''
  const requestId = ++latestSolution
  try {
    const solution = await fetchSolution(learnerId, questionId)
    if (requestId !== latestSolution || lastAnswered.value?.id !== questionId) return
    revealedSolution.value = solution
  } catch (caught) {
    if (requestId !== latestSolution || lastAnswered.value?.id !== questionId) return
    // 404 有两种语义（还没作答 / 题不存在或旧题没有步骤），后端把话说清了：
    // 优先显示响应体里的 detail，取不到才退回通用文案。
    if (caught instanceof SolutionError && caught.status === 404) {
      solutionError.value = caught.detail ?? '先自己算一算，再来看这道题的步骤吧。'
    } else {
      solutionError.value = caught instanceof Error ? caught.message : '加载解题步骤失败'
    }
  } finally {
    if (requestId === latestSolution) solutionBusy.value = false
  }
}

async function loadTutorHistory(options: { keepStreaming?: boolean } = {}): Promise<void> {
  const requestId = ++latestHistory
  const targetQuestionId = tutorQuestionId.value
  try {
    const query =
      targetQuestionId === null ? '' : `?question_id=${encodeURIComponent(targetQuestionId)}`
    const response = await fetch(`/api/tutor${query}`, {
      headers: { 'X-Learner-Id': learnerId },
    })
    if (!response.ok) throw new Error(`加载对话失败（${response.status}）`)
    const loaded = (await response.json()) as TutorMessage[]
    // 请求途中已经换题或又发起了新的历史请求：这份结果属于旧题，丢弃。
    if (requestId !== latestHistory || targetQuestionId !== tutorQuestionId.value) return
    if (options.keepStreaming === true) {
      // 流式已收尾：历史接替临时气泡，不必先清空造成闪烁。
      tutorAbort = null
      streaming.value = false
      streamingText.value = ''
    } else {
      resetStreaming()
    }
    tutorMessages.value = loaded
    tutorError.value = ''
    await scrollTutorToBottom()
  } catch (caught) {
    if (requestId !== latestHistory || targetQuestionId !== tutorQuestionId.value) return
    tutorError.value = caught instanceof Error ? caught.message : '加载对话失败'
  }
}

async function askTutor(
  message: string,
  questionId: string | null = tutorQuestionId.value,
): Promise<void> {
  const text = message.trim()
  tutorError.value = ''
  tutorFailedAsk.value = null
  // 上一次提问还在接收就先掐掉：同一时刻右栏只该有一条在长的回复。
  resetStreaming()
  const askId = ++latestAsk
  const controller = new AbortController()
  tutorAbort = controller
  tutorBusy.value = true
  streaming.value = true
  tutorAnnouncement.value = '小芽正在想…'
  let announcedDelta = false
  const targetQuestionId = questionId
  // 学习者的话先上屏：流式期间也要看得见自己问了什么（历史收尾时会被库里的那条替换）。
  let optimistic: TutorMessage | null = null
  if (text !== '') {
    optimistic = { role: 'learner', text, degraded: false, created_at: new Date().toISOString() }
    tutorMessages.value = [...tutorMessages.value, optimistic]
  }
  try {
    const result = await streamTutorReply(
      learnerId,
      { message: text, question_id: targetQuestionId },
      (delta) => {
        // 已被新请求取代或已换题：旧流的迟到片段绝不写进当前题的对话。
        if (askId !== latestAsk) return
        if (!announcedDelta) {
          announcedDelta = true
          tutorAnnouncement.value = '小芽正在回复…'
        }
        streamingText.value += delta
        void scrollTutorToBottom()
      },
      controller.signal,
    )
    if (askId !== latestAsk) return
    // 以 done 的正文为准：中途泄题时后端已把整段换成兜底提示，之前的片段要丢掉。
    streamingText.value = result.text
    streaming.value = false
    // 收尾后重拉历史：库里的那条才是权威（含 degraded 与时间戳），也顺带覆盖幂等路径。
    await loadTutorHistory({ keepStreaming: true })
    if (askId !== latestAsk) return
    tutorAnnouncement.value = '小芽回复完成。'
  } catch (caught) {
    if (optimistic !== null) {
      tutorMessages.value = tutorMessages.value.filter((entry) => entry !== optimistic)
    }
    // 自己主动掐掉的（换题、重拉历史、离开页面）不算失败，别弹红字。
    if (caught instanceof DOMException && caught.name === 'AbortError') return
    if (askId !== latestAsk) return
    streamingText.value = ''
    // 题目找不到了（换了库或 ID 失效）：说清原因，别让它冒充成一次普通的提问失败。
    if (caught instanceof TutorStreamError && caught.status === 404) {
      tutorError.value = '这道题已经找不到了，刷新页面就能继续就当前题提问。'
    } else {
      tutorFailedAsk.value = { message: text, questionId: targetQuestionId }
      tutorError.value = caught instanceof Error ? caught.message : '提问失败'
    }
    tutorAnnouncement.value = `小芽回复失败：${tutorError.value}`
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
  await nextTick()
  tutorInput.value?.focus()
}

async function askPrompt(text: string): Promise<void> {
  if (tutorBusy.value) return
  tutorDraft.value = ''
  void askTutor(text)
  await nextTick()
  tutorInput.value?.focus()
}

async function retryTutor(): Promise<void> {
  const failed = tutorFailedAsk.value
  if (failed === null || tutorBusy.value) return
  await askTutor(failed.message, failed.questionId)
  await nextTick()
  tutorInput.value?.focus()
}

async function handleTutorHelp(): Promise<void> {
  if (narrow.value) {
    mobileTutorOpen.value = true
    await nextTick()
    tutorBackBtn.value?.focus()
  } else {
    await nextTick()
    tutorInput.value?.focus()
  }
  if (
    phase.value === 'ready' &&
    !tutorBusy.value &&
    tutorMessages.value.length === 0 &&
    tutorFailedAsk.value === null
  ) {
    void askTutor('给我一点提示')
  }
}

async function closeMobileTutor(returnFocus = true): Promise<void> {
  if (!mobileTutorOpen.value) return
  mobileTutorOpen.value = false
  if (returnFocus) {
    await nextTick()
    tutorTriggerEl.value?.focus()
  }
}

async function scrollTutorToBottom(): Promise<void> {
  await nextTick()
  const log = tutorLog.value
  if (log !== null) log.scrollTop = log.scrollHeight
}
</script>

<template>
  <section class="practice-page">
    <div class="practice-head">
      <div>
        <h1 tabindex="-1">
          {{ question?.knowledge_point.name ?? (loadError !== '' ? '练习' : '正在取题…') }}
        </h1>
        <div v-if="question" class="meta">
          <span class="meta-item">
            <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
              <path :d="ICON_PATHS.level" />
            </svg>
            难度档：{{ difficultyText || '—' }}
          </span>
          <button class="meta-item meta-btn" type="button" @click="emit('navigate', 'tasks')">
            <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
              <path :d="ICON_PATHS.task" />
            </svg>
            <span>{{ taskText }}<template v-if="taskNote"> · {{ taskNote }}布置</template></span>
          </button>
        </div>
      </div>
      <div v-if="question || progress" class="progress-box">
        <div class="progress-top">
          <span>掌握度</span>
          <b>{{ currentMastery !== null ? `${masteryPercent(currentMastery)}%` : '—' }}</b>
        </div>
        <div class="track">
          <div
            :style="{
              width: `${currentMastery !== null ? masteryPercent(currentMastery) : 0}%`,
            }"
          ></div>
        </div>
      </div>
    </div>

    <div class="desk">
      <section class="sheet">
        <template v-if="phase === 'loading'">
          <div v-if="loadError !== ''" class="sheet-state">
            <p class="error" role="alert">{{ loadError }}</p>
            <button class="btn" type="button" @click="retryLoad">重新取题</button>
          </div>
          <p v-else class="loading sheet-state" role="status">正在取题…</p>
        </template>

        <template v-else-if="question">
          <div class="sheet-top">
            <span class="q-label">第 {{ questionNumber }} 题</span>
            <button
              v-if="!props.immersive && exampleReady && (example || exampleMissing)"
              class="example-btn"
              type="button"
              :aria-expanded="exampleOpen"
              @click="toggleExample"
            >
              <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.book" />
              </svg>
              {{ exampleOpen ? '收起例题' : '看例题' }}
              <svg class="ic chev" :class="{ open: exampleOpen }" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.down" />
              </svg>
            </button>
          </div>

          <div
            v-if="exampleOpen && !props.immersive && exampleReady && (example || exampleMissing)"
            class="worked"
          >
            <template v-if="example">
              <b>{{ example.stem }}</b>
              <p>{{ example.explanation }}</p>
            </template>
            <p v-else class="dim">例题暂时取不到，直接做下面的题吧。</p>
          </div>

          <p v-if="question.degraded" class="degraded-note">{{ DEGRADED_NOTES.question }}</p>
          <p class="stem">{{ question.stem }}</p>

          <div class="answer-row">
            <label class="answer-label" for="answer-input">我的答案</label>
            <input
              id="answer-input"
              ref="answerInput"
              v-model="answer"
              class="answer-inp"
              placeholder="?"
              inputmode="numeric"
              autocomplete="off"
              enterkeyhint="done"
              :readonly="phase !== 'ready'"
              :disabled="phase === 'submitting'"
              @keyup.enter="submitAnswer"
            />
          </div>

          <div
            v-if="lastAnswered"
            ref="feedbackEl"
            class="feedback"
            :class="lastAnswered.correct ? 'ok' : 'wrong'"
            tabindex="-1"
            role="status"
            aria-live="polite"
          >
            <template v-if="lastAnswered.correct">
              <div class="fb-head">
                <span class="fb-icon ok" aria-hidden="true">
                  <svg class="ic" viewBox="0 0 24 24">
                    <path :d="ICON_PATHS.check" />
                  </svg>
                </span>
                <b>答对了！</b>
              </div>
              <p class="fb-meta">
                第 {{ lastAnswered.number }} 题 · {{ lastAnswered.pointName }} · 你的答案：{{
                  lastAnswered.answer
                }}
              </p>
              <p v-if="solutionMissing" class="degraded-note">{{ OLD_QUESTION_NOTE }}</p>
              <div v-else-if="revealedSolution !== ''" class="steps">
                <p class="steps-title">解题步骤</p>
                <p class="steps-body">{{ revealedSolution }}</p>
              </div>
            </template>
            <template v-else>
              <div class="fb-head">
                <span class="fb-icon wrong" aria-hidden="true">
                  <svg class="ic" viewBox="0 0 24 24">
                    <path :d="ICON_PATHS.cross" />
                  </svg>
                </span>
                <b>答错了，看看提示。</b>
              </div>
              <p class="fb-meta">
                第 {{ lastAnswered.number }} 题 · 你填了 {{ lastAnswered.answer }}。小芽会给你提示。
              </p>
              <button
                class="link-btn steps-toggle"
                type="button"
                :disabled="solutionBusy"
                @click="toggleSolution(lastAnswered.id)"
              >
                {{
                  solutionBusy
                    ? '正在取解题步骤…'
                    : revealedSolution !== ''
                      ? '收起步骤'
                      : '看解题步骤'
                }}
              </button>
              <div v-if="revealedSolution !== ''" class="steps">
                <p class="steps-title">解题步骤</p>
                <p class="steps-body">{{ revealedSolution }}</p>
              </div>
              <p v-if="solutionError" class="error" role="alert">{{ solutionError }}</p>
            </template>
          </div>

          <p v-if="submitError" class="status-line" role="alert">{{ submitError }}</p>

          <div class="actions">
            <button
              ref="tutorTriggerEl"
              class="link-btn tutor-trigger"
              type="button"
              aria-controls="tutor-panel"
              :aria-expanded="narrow ? mobileTutorOpen : undefined"
              @click="handleTutorHelp"
            >
              <span class="mobile-buddy" aria-hidden="true">
                <svg width="33" height="33" viewBox="0 0 70 70">
                  <circle cx="35" cy="37" r="32" fill="#c8ebde" />
                  <path fill="#009980" d="M35 27Q13 22 16 4Q36 5 35 27" />
                  <path fill="#5db74b" d="M35 26Q34 2 58 2Q59 23 35 26" />
                  <path
                    d="M35 30V19L47 11M35 24 25 13"
                    fill="none"
                    stroke="#057959"
                    stroke-width="3"
                    stroke-linecap="round"
                  />
                  <rect x="4" y="34" width="62" height="17" rx="8" fill="#ffab47" />
                  <rect
                    x="9"
                    y="21"
                    width="52"
                    height="41"
                    rx="19"
                    fill="#fff"
                    stroke="#0a8b79"
                    stroke-width="2"
                  />
                  <rect x="15" y="28" width="40" height="27" rx="13" fill="#164b50" />
                  <path
                    stroke="white"
                    stroke-width="4"
                    stroke-linecap="round"
                    d="M26 37v4m18-4v4"
                  />
                  <path
                    d="M31 46q4 5 8 0"
                    stroke="#9bf7d0"
                    fill="none"
                    stroke-width="2.4"
                    stroke-linecap="round"
                  />
                </svg>
              </span>
              <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS[isAnswered ? 'messages' : 'lamp']" />
              </svg>
              {{ isAnswered ? '问小芽' : '给我提示' }}
            </button>
            <button
              v-if="isAnswered"
              class="primary-btn"
              type="button"
              @click="continueToNext"
            >
              继续下一题
              <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.arrow" />
              </svg>
            </button>
            <button
              v-else
              class="primary-btn"
              type="button"
              :disabled="phase !== 'ready' || answer.trim() === '' || !question"
              @click="submitAnswer"
            >
              {{ submitting ? '正在提交…' : '提交答案' }}
              <svg v-if="!submitting" class="ic" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.enter" />
              </svg>
            </button>
          </div>
        </template>
      </section>

      <aside
        id="tutor-panel"
        ref="tutorPanel"
        class="companion"
        :class="{ 'sheet-open': mobileTutorOpen }"
        aria-label="小芽 Tutor"
        :role="mobileTutorOpen ? 'dialog' : undefined"
        :aria-modal="mobileTutorOpen ? 'true' : undefined"
      >
        <p class="sr-only" role="status" aria-live="polite">{{ tutorAnnouncement }}</p>
        <button
          ref="tutorBackBtn"
          class="back-btn"
          type="button"
          @click="closeMobileTutor()"
        >
          <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
            <path :d="ICON_PATHS.left" />
          </svg>
          返回练习
        </button>

        <div class="tutor-title">
          <svg class="buddy" aria-hidden="true" viewBox="0 0 70 70">
            <circle cx="35" cy="37" r="32" fill="#c8ebde" />
            <path fill="#009980" d="M35 27Q13 22 16 4Q36 5 35 27" />
            <path fill="#5db74b" d="M35 26Q34 2 58 2Q59 23 35 26" />
            <path
              d="M35 30V19L47 11M35 24 25 13"
              fill="none"
              stroke="#057959"
              stroke-width="3"
              stroke-linecap="round"
            />
            <rect x="4" y="34" width="62" height="17" rx="8" fill="#ffab47" />
            <rect
              x="9"
              y="21"
              width="52"
              height="41"
              rx="19"
              fill="#fff"
              stroke="#0a8b79"
              stroke-width="2"
            />
            <rect x="15" y="28" width="40" height="27" rx="13" fill="#164b50" />
            <path stroke="white" stroke-width="4" stroke-linecap="round" d="M26 37v4m18-4v4" />
            <path
              d="M31 46q4 5 8 0"
              stroke="#9bf7d0"
              fill="none"
              stroke-width="2.4"
              stroke-linecap="round"
            />
          </svg>
          <div class="tutor-heading">
            <h2>小芽 Tutor</h2>
            <p v-if="tutorTargetQuestion" class="tutor-target">
              第 {{ tutorTargetQuestion.number }} 题 · {{ tutorTargetQuestion.stem }}
            </p>
            <p v-else class="tutor-target">正在取题…</p>
          </div>
        </div>

        <div
          ref="tutorLog"
          class="chat"
          role="region"
          aria-label="本题对话"
          :aria-busy="streaming"
          tabindex="0"
        >
          <p v-if="degradedVisible" class="degraded-note">{{ DEGRADED_NOTES.tutor }}</p>
          <div class="bubble tutor greeting">
            <strong>你好，我是小芽！</strong>
            我们一起看看这道题吧。你想先自己算，还是听一点提示？
          </div>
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
            class="bubble"
            :class="item.message.role === 'learner' ? 'mine' : 'tutor'"
          >
            {{ item.message.text }}
          </div>
          <!-- 正在接收的这一条：收尾后由重拉的历史接替，光标只在接收期间闪。 -->
          <div
            v-if="streaming || streamingText !== ''"
            class="bubble tutor streaming-bubble"
            aria-live="off"
          >
            <span v-if="streamingText === ''" class="dim">正在想…</span>{{ streamingText
            }}<span v-if="streaming" class="cursor" aria-hidden="true">▍</span>
          </div>
          <p v-if="streaming" class="reply-state">
            {{ streamingText === '' ? '小芽正在想…' : '小芽正在回复…' }}
          </p>
          <p v-if="tutorError" class="error tutor-error" role="alert">{{ tutorError }}</p>
          <button
            v-if="tutorFailedAsk !== null && !tutorBusy"
            class="btn ghost retry-btn"
            type="button"
            @click="retryTutor"
          >
            重新提问
          </button>
        </div>

        <div class="tutor-footer">
          <div class="prompts">
            <button
              class="prompt-btn"
              type="button"
              :disabled="tutorBusy"
              @click="askPrompt('第一步怎么做？')"
            >
              <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.lamp" />
              </svg>
              第一步怎么做？
            </button>
            <button
              class="prompt-btn"
              type="button"
              :disabled="tutorBusy"
              @click="askPrompt('怎么检查？')"
            >
              怎么检查？
            </button>
          </div>
          <form class="compose" @submit.prevent="sendTutorMessage">
            <input
              ref="tutorInput"
              v-model="tutorDraft"
              class="tutor-inp"
              aria-label="向小芽提问"
              :placeholder="tutorBusy ? '小芽正在回复…' : '有问题就问我吧…'"
              autocomplete="off"
              enterkeyhint="send"
            />
            <button
              class="send-btn"
              type="submit"
              aria-label="发送"
              :disabled="tutorBusy || tutorDraft.trim() === ''"
            >
              <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.send" />
              </svg>
            </button>
          </form>
        </div>
      </aside>
    </div>

    <div v-if="mobileTutorOpen" class="sheet-backdrop" @click="closeMobileTutor()"></div>

    <details v-if="!props.immersive" class="blk summary-blk">
      <summary>📊 看板摘要</summary>
      <div class="blk-body">
        <template v-if="currentEntry !== null && currentMastery !== null">
          当前知识点掌握度 <b>{{ masteryPercent(currentMastery) }}%</b>（达标线
          {{ masteryPercent(currentEntry.threshold) }}%）
          <!-- 必须带 .bar 基类：轨道高度、填充与达标线竖线的样式都挂在 .bar 上，只写 .summary-bar 会得到一条 0 高的空 div。 -->
          <div class="bar summary-bar">
            <i :style="{ width: masteryPercent(currentMastery) + '%' }"></i>
            <span class="mark" :style="{ left: currentEntry.threshold * 100 + '%' }"></span>
          </div>
        </template>
        <p v-else class="dim">这个知识点还没练出掌握度。</p>
        <p class="tiny summary-position">{{ positionText }}</p>
        <button class="link-btn" type="button" @click="emit('navigate', 'analytics')">
          查看学习分析 →
        </button>
        <p v-if="progressError" class="error">{{ progressError }}</p>
      </div>
    </details>
  </section>
</template>

<style scoped>
.practice-page { display: flex; flex-direction: column; }

.practice-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 1rem;
  flex-wrap: wrap;
  margin: 0.5rem 0 1.5rem;
}
.practice-head h1 {
  margin: 0;
  font-size: clamp(1.5rem, 2.6vw, 2rem);
  line-height: 1.35;
  letter-spacing: 0.015em;
  font-weight: 800;
  outline: none;
}
.meta {
  display: flex;
  gap: 1rem;
  align-items: center;
  flex-wrap: wrap;
  color: var(--text2);
  font-size: 0.94rem;
  margin-top: 0.5rem;
}
.meta-item { display: inline-flex; align-items: center; gap: 0.375rem; }
.meta-btn {
  border: none;
  background: none;
  padding: 0 0.25rem;
  margin: -0.5rem 0;
  min-height: 2.75rem;
  cursor: pointer;
  color: inherit;
  font: inherit;
  border-radius: 0.5rem;
}
.meta-btn:hover { background: var(--hover); }
.meta .ic { width: 1.125rem; height: 1.125rem; }

.progress-box { width: 12.1875rem; flex: none; color: var(--text2); font-size: 0.95rem; }
.progress-top { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; }
.progress-top b { color: var(--green); font-size: 1.15rem; }
.track { height: 0.5625rem; background: #dfe8e2; border-radius: 999px; margin-top: 0.5rem; overflow: hidden; }
.track > div { height: 100%; background: #18a889; border-radius: inherit; transition: width 0.24s; }

.desk {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(20rem, 32%);
  gap: 1.5rem;
  align-items: stretch;
}

.sheet {
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 1.625rem;
  box-shadow: 0 0.3125rem 0 #e8eee8;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 30rem;
  padding: 1.5rem clamp(1.25rem, 3vw, 2.5rem) 0;
  position: relative;
}
.sheet-state {
  margin: auto 0;
  padding: 2rem 0;
  text-align: center;
  display: grid;
  gap: 0.75rem;
  justify-items: center;
}

.sheet-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  flex-wrap: wrap;
}
.q-label {
  display: inline-flex;
  align-items: center;
  gap: 0.5625rem;
  font-weight: 700;
  color: var(--green);
  font-size: 1.05rem;
}
.q-label::before {
  content: '';
  width: 0.3125rem;
  height: 1.125rem;
  border-radius: 0.25rem;
  background: #0dab8b;
}
.example-btn {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  min-height: 2.75rem;
  padding: 0 0.5rem;
  border: none;
  border-radius: 0.75rem;
  background: none;
  color: var(--green);
  font-weight: 600;
  font-size: 0.96rem;
  cursor: pointer;
  transition: background 0.15s;
}
.example-btn:hover { background: #e4f6ed; }
.example-btn .ic { width: 1.125rem; height: 1.125rem; }
.chev { transition: transform 0.15s; }
.chev.open { transform: rotate(180deg); }

.worked {
  margin: 0.75rem 0 0.375rem;
  padding: 1.125rem 1.375rem;
  border-radius: 0.9375rem;
  background: #fff7dd;
  font-size: var(--body);
  animation: enter 0.16s ease-out;
}
.worked b { display: block; font-size: 1.15em; margin-bottom: 0.25rem; }
.worked p { margin: 0; }

.stem {
  margin: 1rem 0 0;
  font-size: calc(var(--body) * 1.45);
  font-weight: 600;
  line-height: 1.85;
  letter-spacing: 0.015em;
  overflow-wrap: anywhere;
  text-wrap: pretty;
}

.answer-row {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
  margin: 1.5rem 0 1.75rem;
}
.answer-label { font-size: var(--meta2); color: var(--text2); font-weight: 600; }
.answer-inp {
  width: 8.5rem;
  max-width: 100%;
  height: 3.75rem;
  padding: 0 0.5rem;
  text-align: center;
  font: 700 2rem/1.2 'Trebuchet MS', Arial, sans-serif;
  letter-spacing: -0.025em;
  border: 2px solid #339d89;
  border-radius: 1rem;
  background: #f2fcf8;
  color: var(--green);
  box-shadow: 0 3px 0 #c6ecdf;
  caret-color: var(--green);
}
.answer-inp::placeholder { color: #71ada0; }
.answer-inp:read-only { border-color: #bdcec8; box-shadow: none; background: #f4f7f5; color: var(--text); }
.answer-inp:disabled { background: #f4f7f5; color: var(--text2); }
.answer-inp:focus { outline: 3px solid var(--focus); outline-offset: 2px; }

.feedback {
  margin: 0 0 1rem;
  padding: 1rem 1.375rem;
  border-radius: 1rem;
  font-size: var(--body);
  animation: enter 0.16s ease-out;
}
.feedback.ok { background: #fffef8; border: 1px solid #e9e1bb; color: var(--text); }
.feedback.wrong { background: #fff2df; color: #884009; }
.feedback:focus-visible { outline: 3px solid var(--focus); outline-offset: 3px; }
.fb-head { display: flex; align-items: center; gap: 0.5rem; }
.fb-head b { font-size: 1.2em; }
.fb-icon { display: inline-grid; place-items: center; width: 1.6875rem; height: 1.6875rem; border-radius: 50%; flex: none; }
.fb-icon.ok { background: #13845d; color: #fff; animation: pop 0.24s ease-out; }
.fb-icon.wrong { background: #c25b0a; color: #fff; }
.fb-icon .ic { width: 1rem; height: 1rem; stroke-width: 2.6; }
.fb-meta { margin: 0.5rem 0 0; font-size: var(--meta2); }
.steps { margin-top: 0.5rem; line-height: 1.8; }
.steps-title { margin: 0 0 0.25rem; font-weight: 700; font-size: var(--meta2); }
.steps-body { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.steps-toggle { font-size: var(--body); margin-top: 0.25rem; }

.status-line { margin: 0 0 0.75rem; color: var(--bad-t); font-size: var(--meta2); }

.actions {
  border-top: 1px solid #e2eae4;
  margin-top: auto;
  padding: 1.25rem 0 1.5rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  flex-wrap: wrap;
}
.tutor-trigger { font-size: var(--body); padding: 0 0.5rem; margin-left: -0.5rem; white-space: nowrap; }
.mobile-buddy { display: none; }
.primary-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.625rem;
  min-height: 3.25rem;
  min-width: 11.5rem;
  padding: 0 1.75rem;
  border: none;
  border-radius: 0.9375rem;
  background: var(--green);
  color: #fff;
  font-size: calc(var(--body) * 1.07);
  font-weight: 700;
  box-shadow: 0 0.25rem 0 var(--green-strong);
  cursor: pointer;
  transition: background 0.15s, transform 0.12s;
}
.primary-btn:hover { background: #008976; }
.primary-btn:active { transform: translateY(2px); box-shadow: 0 1px 0 var(--green-strong); }
.primary-btn:disabled { cursor: default; opacity: 0.6; }
.primary-btn .ic { width: 1.25rem; height: 1.25rem; }

.companion {
  background: var(--mint-soft);
  border: 1px solid #cce7dd;
  border-radius: 1.625rem;
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
  padding: 1.5rem;
  min-width: 0;
  position: sticky;
  top: 6rem;
  max-height: calc(100vh - 7.5rem);
}
.back-btn { display: none; }
.tutor-title { display: flex; align-items: center; gap: 0.8125rem; }
.buddy { width: 3.6875rem; height: 3.6875rem; flex: none; }
.tutor-heading { min-width: 0; }
.tutor-heading h2 { margin: 0; font-size: 1.25rem; line-height: 1.3; }
.tutor-target { margin: 0.1875rem 0 0; color: #41645c; font-size: 0.92rem; overflow-wrap: anywhere; }

.chat {
  flex: 1 1 11.875rem;
  min-height: 9.375rem;
  overflow: auto;
  overflow-wrap: anywhere;
  padding: 1px 4px 4px 1px;
  scrollbar-width: thin;
}
.bubble {
  margin: 0 0.625rem 0.875rem 0;
  padding: 0.9375rem 1.125rem;
  border-radius: 0.25rem 1.125rem 1.125rem;
  background: #fff;
  box-shadow: 0 2px 2px rgba(22, 76, 64, 0.06);
  font-size: var(--body);
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-word;
}
.bubble strong { display: block; margin-bottom: 0.25rem; }
.bubble.mine {
  margin: 0.875rem 0 0.875rem auto;
  width: fit-content;
  max-width: 88%;
  background: #126d61;
  color: #fff;
  border-radius: 1.125rem 0.25rem 1.125rem 1.125rem;
}
.bubble.streaming-bubble { animation: enter 0.22s ease-out both; }
.reply-state { margin: 0.25rem 0 0; font-size: 0.9rem; color: #356554; }
.tutor-error { margin: 0.5rem 0 0; }
.retry-btn { margin: 0.5rem 0 0; }

.cursor { animation: blink 1s steps(1) infinite; }
@keyframes blink { 50% { opacity: 0; } }

.earlier-btn { align-self: flex-start; font-size: var(--meta); margin-bottom: 0.25rem; }

.tutor-footer { display: grid; gap: 0.875rem; }
.prompts { display: flex; gap: 0.5625rem; flex-wrap: wrap; }
.prompt-btn {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  min-height: 2.75rem;
  padding: 0 0.875rem;
  border: 1px solid #a9d7c8;
  border-radius: 1.5625rem;
  background: #f6fffb;
  color: #07695f;
  font-size: calc(var(--body) * 0.92);
  font-weight: 600;
  cursor: pointer;
}
.prompt-btn:hover { background: #fff; border-color: var(--green); }
.prompt-btn:disabled { cursor: default; opacity: 0.6; }
.prompt-btn .ic { width: 1.125rem; height: 1.125rem; }

.compose {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  padding: 0.4375rem;
  border: 1px solid #b9d7cd;
  border-radius: 1.0625rem;
  background: #fff;
}
.tutor-inp {
  flex: 1;
  min-width: 0;
  height: 2.75rem;
  padding: 0.25rem 0.375rem 0.25rem 0.5625rem;
  border: none;
  border-radius: 0.625rem;
  background: transparent;
  color: var(--text);
  font-size: max(16px, var(--body));
}
.tutor-inp:focus { outline: 2px solid var(--focus); outline-offset: 1px; }
.send-btn {
  width: 2.75rem;
  height: 2.75rem;
  flex: none;
  display: inline-grid;
  place-items: center;
  border: none;
  border-radius: 0.75rem;
  background: var(--green);
  color: #fff;
  cursor: pointer;
}
.send-btn:hover { background: #008976; }
.send-btn:disabled { cursor: default; opacity: 0.6; }
.send-btn .ic { width: 1.25rem; height: 1.25rem; }

.sheet-backdrop {
  display: none;
  position: fixed;
  inset: 0;
  z-index: 25;
  background: rgba(9, 47, 56, 0.38);
}

.summary-blk { margin-top: 1.5rem; }
.summary-bar { max-width: 21.25rem; display: block; margin: 0.5rem 0 0.75rem; }
.summary-position { margin: 0 0 0.25rem; }

:global(body.tutor-sheet-open) { overflow: hidden; }

@media (max-width: 1050px) {
  .desk { gap: 1rem; grid-template-columns: minmax(0, 1fr) 19.375rem; }
  .companion { padding: 1.125rem; }
}

@media (max-width: 880px) {
  .desk { display: block; }
  .sheet { min-height: 0; }
  .companion { display: none; }
  .companion.sheet-open {
    display: flex;
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    top: auto;
    z-index: 30;
    width: min(100%, 35rem);
    margin: 0 auto;
    height: min(38.125rem, 92dvh);
    max-height: 92dvh;
    border-radius: 1.625rem 1.625rem 0 0;
    border-bottom: none;
    padding: 0.75rem 1.25rem max(1.25rem, env(safe-area-inset-bottom));
    overflow: auto;
    box-shadow: 0 -0.625rem 1.875rem rgba(9, 47, 56, 0.2);
  }
  .sheet-backdrop { display: block; }
  .back-btn {
    display: inline-flex;
    align-items: center;
    align-self: flex-start;
    gap: 0.375rem;
    min-height: 2.75rem;
    padding: 0 0.5rem;
    margin-left: -0.5rem;
    border: none;
    border-radius: 0.75rem;
    background: none;
    color: var(--green);
    font-weight: 600;
    font-size: 1rem;
    cursor: pointer;
  }
  .back-btn:hover { background: #e4f6ed; }
  .back-btn .ic { width: 1.125rem; height: 1.125rem; }
  .mobile-buddy { display: inline-flex; }
  .tutor-trigger > .ic { display: none; }
  .tutor-trigger { padding-left: 0.25rem; }
  .practice-head { margin: 0.25rem 0 1.125rem; }
  .stem { font-size: calc(var(--body) * 1.25); line-height: 1.75; }
}

@media (max-width: 580px) {
  .practice-head { gap: 0.375rem; }
  .practice-head h1 { font-size: 1.38rem; }
  .meta { font-size: calc(var(--body) * 0.82); gap: 0.375rem; margin-top: 0.625rem; }
  .meta .ic { width: 1rem; height: 1rem; }
  .progress-box { width: 5.625rem; font-size: 0.8rem; align-self: flex-start; }
  .progress-top b { font-size: 0.93rem; }
  .track { height: 0.375rem; margin-top: 0.25rem; }
  .sheet { border-radius: 1.25rem; padding: 0.75rem 1.1875rem 0; }
  .q-label { font-size: 0.96rem; }
  .example-btn { font-size: 0.89rem; }
  .stem { margin-top: 0.75rem; }
  .answer-row { margin: 1.25rem 0 1.5rem; gap: 0.5rem; }
  .answer-inp { width: 7.25rem; height: 3.25rem; font-size: 1.75rem; border-radius: 0.8125rem; }
  .feedback { padding: 0.75rem 0.875rem; margin-bottom: 0.875rem; }
  .actions { padding: 1rem 0 1.25rem; gap: 0.375rem; }
  .tutor-trigger { font-size: var(--body); padding: 0 0.5rem; }
  .primary-btn { min-width: 0; flex: 1; padding: 0 0.625rem; gap: 0.5rem; min-height: 3.125rem; }
  .worked { padding: 0.75rem; margin: 0.5rem 0; }
  .companion.sheet-open { padding: 0.75rem 1.25rem max(1.25rem, env(safe-area-inset-bottom)); gap: 0.75rem; }
  .buddy { width: 2.75rem; height: 2.75rem; }
  .tutor-heading h2 { font-size: 1.125rem; }
}

@media (max-width: 370px) {
  .meta { gap: 0.25rem; }
  .progress-box { width: 4.875rem; }
  .sheet { padding-left: 0.875rem; padding-right: 0.875rem; }
  .actions { gap: 0.1875rem; }
  .primary-btn .ic { display: none; }
  .tutor-trigger { padding: 0 0.25rem; }
  .mobile-buddy svg { width: 1.625rem; height: 1.625rem; }
}

@media (max-height: 530px) {
  .companion.sheet-open {
    height: 100dvh;
    max-height: 100dvh;
    gap: 0.5rem;
    padding-top: 0.25rem;
    padding-bottom: 0.25rem;
  }
  .companion.sheet-open .prompts { display: none; }
  .companion.sheet-open .buddy { display: none; }
  .companion.sheet-open .chat { min-height: 4.5rem; }
}
</style>
