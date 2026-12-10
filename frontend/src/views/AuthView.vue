<script setup lang="ts">
import { ref } from 'vue'

import {
  learnerAccount,
  loginLearner,
  logoutLearner,
  registerLearner,
} from '../auth'
import { ApiError } from '../http'

const emit = defineEmits<{ navigate: [view: 'practice' | 'settings'] }>()

const regName = ref('')
const regPassword = ref('')
const loginName = ref('')
const loginPassword = ref('')
const error = ref('')
const busy = ref(false)

async function run(action: () => Promise<unknown>): Promise<void> {
  error.value = ''
  busy.value = true
  try {
    await action()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : '网络异常，请稍后再试'
  } finally {
    busy.value = false
  }
}

function register(): void {
  void run(() => registerLearner(regName.value, regPassword.value))
}

function login(): void {
  void run(() => loginLearner(loginName.value, loginPassword.value))
}

function logout(): void {
  void run(logoutLearner)
}
</script>

<template>
  <section class="auth-page">
    <div class="page-title">账号</div>
    <div class="page-sub">默认免注册；注册只为换设备续学，不注册照常打开即练。</div>

    <div v-if="error" class="callout bad">
      <span class="ci">❌</span>
      <div>{{ error }}</div>
    </div>

    <template v-if="learnerAccount?.registered">
      <div class="callout ok">
        <span class="ci">✅</span>
        <div>
          已登录：<b>{{ learnerAccount.username }}</b>。学习进度跟着这条身份走，
          换设备登录就能接上。
        </div>
      </div>

      <div class="blk">
        <header>🔢 我的邀请码</header>
        <div class="blk-body">
          <div class="code">{{ learnerAccount.invite_code }}</div>
          <p class="tiny">
            把 6 位邀请码给指导者，TA 就能在指导者端添加你。邀请码只用来认出「绑定谁」，不是密码。
          </p>
        </div>
      </div>

      <div class="row">
        <button class="btn ghost" type="button" @click="emit('navigate', 'settings')">去设置</button>
        <button class="btn danger" type="button" :disabled="busy" @click="logout">退出登录</button>
        <button class="link-btn" type="button" @click="emit('navigate', 'practice')">继续练习 →</button>
      </div>
    </template>

    <template v-else>
      <div class="callout tip">
        <span class="ci">💡</span>
        <div>
          现在用的是浏览器本地匿名 ID，进度只在这台设备上。注册会把<b>当前进度直接绑定</b>到账号，
          记录一条都不用搬；不注册完全不影响练习。
        </div>
      </div>

      <div class="blk">
        <header>✨ 注册（绑定当前进度）</header>
        <div class="blk-body form">
          <label>
            <span>账号名（2–32 字）</span>
            <input v-model="regName" class="inp" type="text" autocomplete="username" />
          </label>
          <label>
            <span>密码（至少 8 位）</span>
            <input
              v-model="regPassword"
              class="inp"
              type="password"
              autocomplete="new-password"
            />
          </label>
          <button class="btn" type="button" :disabled="busy" @click="register">注册并绑定</button>
        </div>
      </div>

      <div class="blk">
        <header>🔑 已有账号？登录</header>
        <div class="blk-body form">
          <label>
            <span>账号名</span>
            <input v-model="loginName" class="inp" type="text" autocomplete="username" />
          </label>
          <label>
            <span>密码</span>
            <input
              v-model="loginPassword"
              class="inp"
              type="password"
              autocomplete="current-password"
            />
          </label>
          <button class="btn ghost" type="button" :disabled="busy" @click="login">登录</button>
        </div>
      </div>

      <button class="link-btn" type="button" @click="emit('navigate', 'practice')">先去练习 →</button>
    </template>
  </section>
</template>

<style scoped>
.form { display: flex; flex-direction: column; gap: 0.75rem; align-items: flex-start; }
.form label { display: flex; flex-direction: column; gap: 0.25rem; font-size: var(--meta2); }
.form .inp { width: min(20rem, 100%); }
.code {
  font-family: ui-monospace, monospace;
  font-size: 2rem;
  letter-spacing: 0.35em;
  font-weight: 700;
  margin: 0.25rem 0 0.5rem;
}
</style>
