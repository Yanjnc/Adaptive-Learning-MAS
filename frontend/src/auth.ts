/**
 * 账号会话的共享状态与 API 适配：不用状态库，一个模块级 ref 就是两端共用的小状态。
 * Cookie 由浏览器随同源请求带上，前端只管展示与错误提示，不自己判断身份。
 */
import { ref } from 'vue'

import type { Progress } from './api'
import { getLearnerId } from './learner'

export interface LearnerAccount {
  registered: boolean
  learner_id: string
  username: string | null
  invite_code: string | null
}

interface LearnerAuth {
  learner_id: string
  username: string
  invite_code: string
}

export interface GuideAccount {
  username: string
}

export class AuthError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export const learnerAccount = ref<LearnerAccount | null>(null)
export const guideAccount = ref<GuideAccount | null>(null)

interface ApiOptions {
  method?: string
  body?: unknown
  headers?: Record<string, string>
}

async function apiRequest<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const response = await fetch(path, {
    method: options.method ?? 'GET',
    credentials: 'same-origin',
    headers:
      options.body === undefined
        ? options.headers
        : { 'Content-Type': 'application/json', ...options.headers },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!response.ok) throw new AuthError(response.status, await errorDetail(response))
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

async function errorDetail(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: unknown }
    if (typeof payload.detail === 'string') return payload.detail
  } catch {
    // 非 JSON 错误体（网关 502 一类）保留下面的通用提示。
  }
  return `请求失败（${response.status}）`
}

function learnerHeaders(): Record<string, string> {
  return { 'X-Learner-Id': getLearnerId() }
}

function asAccount(auth: LearnerAuth): LearnerAccount {
  return {
    registered: true,
    learner_id: auth.learner_id,
    username: auth.username,
    invite_code: auth.invite_code,
  }
}

/* —— 学习者：不注册照常练，注册只给当前匿名身份加个账号 —— */

export async function loadLearnerAccount(): Promise<LearnerAccount> {
  const account = await apiRequest<LearnerAccount>('/api/learners/session', {
    headers: learnerHeaders(),
  })
  learnerAccount.value = account
  return account
}

export async function registerLearner(username: string, password: string): Promise<LearnerAccount> {
  const auth = await apiRequest<LearnerAuth>('/api/learners/register', {
    method: 'POST',
    headers: learnerHeaders(),
    body: { username, password },
  })
  learnerAccount.value = asAccount(auth)
  return learnerAccount.value
}

export async function loginLearner(username: string, password: string): Promise<LearnerAccount> {
  const auth = await apiRequest<LearnerAuth>('/api/learners/login', {
    method: 'POST',
    body: { username, password },
  })
  learnerAccount.value = asAccount(auth)
  return learnerAccount.value
}

export async function logoutLearner(): Promise<void> {
  await apiRequest<void>('/api/learners/logout', { method: 'POST' })
  learnerAccount.value = {
    registered: false,
    learner_id: getLearnerId(),
    username: null,
    invite_code: null,
  }
}

/* —— 指导者：独立账号与会话 —— */

export async function loadGuideAccount(): Promise<GuideAccount | null> {
  try {
    const account = await apiRequest<GuideAccount>('/guide/session')
    guideAccount.value = account
    return account
  } catch (error) {
    if (error instanceof AuthError && error.status === 401) {
      guideAccount.value = null
      return null
    }
    throw error
  }
}

export async function registerGuide(username: string, password: string): Promise<GuideAccount> {
  const account = await apiRequest<GuideAccount>('/guide/register', {
    method: 'POST',
    body: { username, password },
  })
  guideAccount.value = account
  return account
}

export async function loginGuide(username: string, password: string): Promise<GuideAccount> {
  const account = await apiRequest<GuideAccount>('/guide/login', {
    method: 'POST',
    body: { username, password },
  })
  guideAccount.value = account
  return account
}

export async function logoutGuide(): Promise<void> {
  await apiRequest<void>('/guide/logout', { method: 'POST' })
  guideAccount.value = null
}

/* —— 指导者端取数：绑定列表与某位学习者的掌握度 —— */

export interface BoundLearner {
  learner_id: string
  username: string
  invite_code: string
  bound_at: string
  current_knowledge_point: { id: string; name: string }
  mastered_points: number
  total_points: number
}

export async function loadBoundLearners(): Promise<BoundLearner[]> {
  return apiRequest<BoundLearner[]>('/guide/learners')
}

export async function bindLearner(inviteCode: string): Promise<BoundLearner> {
  return apiRequest<BoundLearner>('/guide/learners', {
    method: 'POST',
    body: { invite_code: inviteCode },
  })
}

export async function unbindLearner(learnerId: string): Promise<void> {
  await apiRequest<void>(`/guide/learners/${encodeURIComponent(learnerId)}`, { method: 'DELETE' })
}

export async function fetchGuideProgress(learnerId: string): Promise<Progress> {
  return apiRequest<Progress>(
    `/guide/learners/${encodeURIComponent(learnerId)}/progress`,
  )
}
