<script setup lang="ts">
import { learnerAccount, logoutLearner } from '../auth'
import type { FontScale } from '../fontScale'
import { FONT_OPTIONS } from '../fontScale'
import { forgetLearner, getLearnerId, shortLearnerId } from '../learner'

const props = defineProps<{ fontScale: FontScale }>()

const emit = defineEmits<{
  'set-font': [scale: FontScale]
  navigate: [view: 'auth']
}>()

const learnerId = getLearnerId()

/**
 * 换一位新学习者。已注册时只清本地 ID 没用——登录 Cookie 仍会盖过它，
 * 所以先退出登录再清匿名 ID；服务端的旧记录不删，只是这台浏览器找不回它。
 */
async function resetLearner(): Promise<void> {
  const registered = learnerAccount.value?.registered === true
  const confirmed = window.confirm(
    registered
      ? '要先退出当前账号并清空本地匿名 ID，才能换一位新学习者；账号里的进度不会删除。确定吗？'
      : '要换一位新学习者吗？这台浏览器会忘记当前的匿名 ID，从头开始练习；之前的进度找不回来。',
  )
  if (!confirmed) return
  try {
    if (registered) await logoutLearner()
  } catch {
    window.alert('退出登录失败，本地数据没有被清空，请稍后重试。')
    return
  }
  forgetLearner()
  window.location.reload()
}
</script>

<template>
  <section class="settings-page">
    <div class="page-title">设置</div>
    <div class="page-sub">字号、匿名数据与账号；不注册也能照常练习。</div>

    <div class="blk">
      <header>🔤 字号</header>
      <div class="blk-body row">
        <div class="seg" role="group" aria-label="字号">
          <button
            v-for="option in FONT_OPTIONS"
            :key="option.value"
            type="button"
            :class="{ on: props.fontScale === option.value }"
            @click="emit('set-font', option.value)"
          >
            {{ option.label }}
          </button>
        </div>
        <span class="tiny">与顶栏入口同源；题面、反馈、Tutor 对话都会跟着变。</span>
      </div>
    </div>

    <div class="blk">
      <header>🗂 数据</header>
      <div class="blk-body row">
        <span class="tiny">我的匿名 ID：<code>{{ shortLearnerId(learnerId) }}</code></span>
        <button class="btn danger" type="button" @click="resetLearner">
          {{ learnerAccount?.registered ? '退出登录并清空本地数据' : '清空本地数据' }}
        </button>
      </div>
    </div>

    <div class="blk">
      <header>👤 账号与邀请码</header>
      <div class="blk-body">
        <template v-if="learnerAccount?.registered">
          <p class="row">
            <span>已登录：<b>{{ learnerAccount.username }}</b></span>
            <span class="tag ok">进度已绑定</span>
          </p>
          <p class="tiny">我的邀请码：<code class="code">{{ learnerAccount.invite_code }}</code></p>
          <p class="tiny">把邀请码给指导者即可绑定；它只认人，不是密码。</p>
          <button class="link-btn" type="button" @click="emit('navigate', 'auth')">管理账号 →</button>
        </template>
        <template v-else>
          <p class="row">
            <span>当前是匿名学习，进度只在这台浏览器。</span>
            <button class="btn ghost" type="button" @click="emit('navigate', 'auth')">
              注册 / 登录
            </button>
          </p>
          <p class="tiny">注册会绑定当前进度，方便换设备续学；不注册不影响练习。</p>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.code { font-family: ui-monospace, monospace; font-size: 1.25rem; letter-spacing: 0.25em; }
</style>
