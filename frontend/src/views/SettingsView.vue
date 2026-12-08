<script setup lang="ts">
import { computed } from 'vue'

import type { FontScale } from '../fontScale'
import { FONT_OPTIONS } from '../fontScale'
import { getLearnerId } from '../learner'

const props = defineProps<{ fontScale: FontScale }>()

const emit = defineEmits<{ 'set-font': [scale: FontScale] }>()

const learnerId = getLearnerId()

const shortLearnerId = computed(() => `${learnerId.slice(0, 6)}…${learnerId.slice(-4)}`)

/**
 * 换一位新学习者：只清掉本地的匿名 ID，刷新后系统会发一个新的。
 * 服务端按匿名 ID 保存的旧记录不会删除，只是这台浏览器再也找不回它，所以确认框要把这点说清。
 */
function forgetLearner(): void {
  const confirmed = window.confirm(
    '要换一位新学习者吗？这台浏览器会忘记当前的匿名 ID，从头开始练习；之前的进度找不回来。',
  )
  if (!confirmed) return
  localStorage.removeItem('learnerId')
  window.location.reload()
}
</script>

<template>
  <section class="settings-page">
    <div class="page-title">设置</div>
    <div class="page-sub">演示范围：字号与匿名数据；账号与邀请码属完整范围（issue #5）</div>

    <div class="blk">
      <header>🔤 字号</header>
      <div class="blk-body row">
        <div class="seg">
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
        <span class="tiny">我的匿名 ID：<code>{{ shortLearnerId }}</code></span>
        <button class="btn danger" type="button" @click="forgetLearner">清空本地数据</button>
      </div>
    </div>
  </section>
</template>
