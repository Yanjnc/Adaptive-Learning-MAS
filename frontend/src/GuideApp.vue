<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { MASTERY_THRESHOLD, masteryPercent, type Progress } from './api'
import {
  AuthError,
  bindLearner,
  fetchGuideProgress,
  guideAccount,
  loadBoundLearners,
  loadGuideAccount,
  loginGuide,
  logoutGuide,
  registerGuide,
  unbindLearner,
  type BoundLearner,
} from './auth'

const emit = defineEmits<{ back: [] }>()

const page = ref<'overview' | 'system'>('overview')
const inviteCode = ref('')
const learners = ref<BoundLearner[]>([])
const selected = ref<Progress | null>(null)
const selectedName = ref('')
const error = ref('')
const busy = ref(false)
const regName = ref('')
const regPassword = ref('')
const loginName = ref('')
const loginPassword = ref('')

async function refresh(): Promise<void> {
  learners.value = await loadBoundLearners()
}

async function run(action: () => Promise<unknown>): Promise<void> {
  error.value = ''
  busy.value = true
  try {
    await action()
  } catch (caught) {
    error.value = caught instanceof AuthError ? caught.message : '网络异常，请稍后再试'
  } finally {
    busy.value = false
  }
}

function register(): void {
  void run(async () => {
    await registerGuide(regName.value, regPassword.value)
    await refresh()
  })
}

function login(): void {
  void run(async () => {
    await loginGuide(loginName.value, loginPassword.value)
    await refresh()
  })
}

function logout(): void {
  void run(async () => {
    await logoutGuide()
    learners.value = []
    selected.value = null
  })
}

function add(): void {
  if (!/^\d{6}$/.test(inviteCode.value)) {
    error.value = '请输入 6 位数字邀请码'
    return
  }
  void run(async () => {
    await bindLearner(inviteCode.value)
    inviteCode.value = ''
    await refresh()
  })
}

function remove(entry: BoundLearner): void {
  if (!window.confirm(`要解除与「${entry.username}」的绑定吗？这位学习者仍能照常练习。`)) return
  void run(async () => {
    await unbindLearner(entry.learner_id)
    if (selectedName.value === entry.username) selected.value = null
    await refresh()
  })
}

function showProgress(entry: BoundLearner): void {
  void run(async () => {
    selected.value = await fetchGuideProgress(entry.learner_id)
    selectedName.value = entry.username
  })
}

onMounted(() => {
  void run(async () => {
    await loadGuideAccount()
    if (guideAccount.value !== null) await refresh()
  })
})
</script>

<template>
  <div v-if="guideAccount" class="guide-app">
    <aside class="sidebar">
      <div class="side-ident">
        <span class="avatar">👩‍🏫</span>
        <span class="side-text">
          <b>{{ guideAccount.username }}</b><br />
          <span class="tiny">指导者</span>
        </span>
      </div>
      <nav class="side-nav">
        <div class="group-title side-text">教学组</div>
        <button
          class="side-item"
          :class="{ active: page === 'overview' }"
          type="button"
          @click="page = 'overview'"
        >
          <span class="ic">📋</span><span class="side-text">总览</span>
        </button>
        <div class="group-title side-text">系统组</div>
        <button
          class="side-item"
          :class="{ active: page === 'system' }"
          type="button"
          @click="page = 'system'"
        >
          <span class="ic">🛠</span><span class="side-text">系统工具</span>
        </button>
      </nav>
    </aside>

    <main class="main">
      <header class="topbar">
        <h1>{{ page === 'overview' ? '总览' : '系统工具' }}</h1>
        <div class="spacer"></div>
        <button class="btn ghost" type="button" @click="emit('back')">返回学习者端</button>
        <button class="btn ghost" type="button" :disabled="busy" @click="logout">退出登录</button>
      </header>

      <div class="content">
        <div v-if="error" class="callout bad">
          <span class="ci">❌</span><div>{{ error }}</div>
        </div>

        <template v-if="page === 'overview'">
          <div class="page-title">学习者总览</div>
          <div class="page-sub">凭学习者设置页里的 6 位邀请码添加；邀请码只解决「绑定谁」，不是登录凭据。</div>

          <div class="blk">
            <header>➕ 添加学习者</header>
            <div class="blk-body row">
              <input
                v-model="inviteCode"
                class="inp code-inp"
                type="text"
                inputmode="numeric"
                maxlength="6"
                placeholder="6 位邀请码"
                aria-label="6 位邀请码"
              />
              <button class="btn" type="button" :disabled="busy" @click="add">添加</button>
            </div>
          </div>

          <div v-if="learners.length === 0" class="callout tip">
            <span class="ci">💡</span>
            <div>还没有绑定学习者。让学习者在设置页找到自己的邀请码，再填到上面。</div>
          </div>

          <details v-for="entry in learners" :key="entry.learner_id" class="blk">
            <summary>
              <span>👤 {{ entry.username }}</span>
              <span class="tag">{{ entry.mastered_points }}/{{ entry.total_points }} 掌握</span>
            </summary>
            <div class="blk-body">
              <p class="tiny">正在练：{{ entry.current_knowledge_point.name }}（{{ entry.current_knowledge_point.id }}）</p>
              <div class="row">
                <button class="btn ghost" type="button" @click="showProgress(entry)">查看掌握度</button>
                <button class="btn danger" type="button" @click="remove(entry)">解除绑定</button>
              </div>
            </div>
          </details>

          <div v-if="selected" class="blk">
            <header>📊 {{ selectedName }} 的掌握度</header>
            <div class="blk-body">
              <div v-for="item in selected.mastery" :key="item.knowledge_point.id" class="mastery-row">
                <span class="name">{{ item.knowledge_point.name }}</span>
                <span class="bar">
                  <i :style="{ width: `${item.mastery === null ? 0 : masteryPercent(item.mastery)}%` }"></i>
                  <span class="mark" :style="{ left: `${MASTERY_THRESHOLD * 100}%` }"></span>
                </span>
                <span class="tiny">{{ item.mastery === null ? '未练' : `${masteryPercent(item.mastery)}%` }}</span>
              </div>
            </div>
          </div>
        </template>

        <section v-else class="placeholder">
          <div class="page-title">系统工具</div>
          <div class="callout tip">
            <span class="ci">💡</span>
            <div>变式题审核、教材语料与图谱构建、Token 统计、系统日志属完整范围，见 issue #8。</div>
          </div>
        </section>
      </div>
    </main>
  </div>

  <section v-else class="guide-auth">
    <div class="page-title">指导者端</div>
    <div class="page-sub">注册登录后凭邀请码绑定学习者，查看进度、布置任务与留言。</div>

    <div v-if="error" class="callout bad">
      <span class="ci">❌</span><div>{{ error }}</div>
    </div>

    <div class="blk">
      <header>🔑 登录</header>
      <div class="blk-body form">
        <label><span>账号名</span><input v-model="loginName" class="inp" type="text" autocomplete="username" /></label>
        <label><span>密码</span><input v-model="loginPassword" class="inp" type="password" autocomplete="current-password" /></label>
        <button class="btn" type="button" :disabled="busy" @click="login">登录</button>
      </div>
    </div>

    <div class="blk">
      <header>✨ 注册</header>
      <div class="blk-body form">
        <label><span>账号名（2–32 字）</span><input v-model="regName" class="inp" type="text" autocomplete="username" /></label>
        <label><span>密码（至少 8 位）</span><input v-model="regPassword" class="inp" type="password" autocomplete="new-password" /></label>
        <button class="btn ghost" type="button" :disabled="busy" @click="register">注册指导者账号</button>
      </div>
    </div>

    <button class="link-btn" type="button" @click="emit('back')">← 返回学习者端（可免注册直接练习）</button>
  </section>
</template>

<style scoped>
.guide-app { display: flex; min-height: 100vh; }
.sidebar {
  width: 14rem;
  flex: none;
  position: sticky;
  top: 0;
  height: 100vh;
  background: var(--panel);
  border-right: 1px solid var(--line);
  padding: 0.75rem 0.5rem;
}
.side-ident { display: flex; align-items: center; gap: 0.5rem; padding: 0.375rem 0.5rem; }
.side-ident b { font-size: var(--meta2); }
.avatar {
  width: 1.75rem; height: 1.75rem; flex: none;
  border: 1px solid var(--line); border-radius: var(--r);
  display: flex; align-items: center; justify-content: center; background: #fff;
}
.side-nav { display: flex; flex-direction: column; gap: 0.125rem; margin-top: 1rem; }
.group-title { padding: 0.5rem 0.5rem 0.25rem; color: var(--text3); font-size: var(--meta); }
.side-item {
  display: flex; align-items: center; gap: 0.5rem; min-height: 2.75rem;
  border: none; border-radius: var(--r); background: none; color: var(--text);
  font-size: var(--meta2); text-align: left; cursor: pointer; padding: 0.375rem 0.5rem;
}
.side-item:hover, .side-item.active { background: var(--hover); }
.side-item .ic { width: 1.25rem; text-align: center; }
.main { flex: 1; min-width: 0; }
.topbar {
  display: flex; align-items: center; gap: 0.5rem;
  padding: 0.625rem 1.125rem; border-bottom: 1px solid var(--line);
  position: sticky; top: 0; background: var(--bg); z-index: 5;
}
.topbar h1 { font-size: 1rem; margin: 0; }
.spacer { flex: 1; }
.content { padding: 1.125rem 1.75rem 3.75rem; max-width: 66.25rem; margin: 0 auto; }
.form { display: flex; flex-direction: column; align-items: flex-start; gap: 0.75rem; }
.form label { display: flex; flex-direction: column; gap: 0.25rem; font-size: var(--meta2); }
.form .inp { width: min(20rem, 100%); }
.code-inp { font-family: ui-monospace, monospace; letter-spacing: 0.2em; }
.guide-auth { max-width: 40rem; margin: 2rem auto; padding: 0 1rem; }
.mastery-row { display: flex; align-items: center; gap: 0.625rem; padding: 0.1875rem 0; }
.mastery-row .name { width: 9rem; font-size: var(--meta2); }
@media (max-width: 768px) {
  .sidebar { width: 3.5rem; }
  .side-text { display: none; }
  .content { padding: 0.875rem; }
}
</style>
