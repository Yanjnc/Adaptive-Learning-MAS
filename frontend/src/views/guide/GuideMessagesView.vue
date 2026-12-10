<script setup lang="ts">
/**
 * 指导者留言页：选一位学习者，写一句话，单向发过去（Story 15）。
 *
 * 单向是有意的：孩子那边只读，想说话去练习页跟 Tutor 说。这里不是聊天窗口，
 * 是「留个话」，所以只有发送框，没有收件箱。
 */
import { computed, onMounted, ref, watch } from 'vue'

import type { GuideMessage } from '../../api'
import { type BoundLearner } from '../../auth'
import { loadSentMessages, sendGuideMessage } from '../../guide'
import { ApiError } from '../../http'
import { formatMoment } from '../../time'

const props = defineProps<{ learners: BoundLearner[] }>()

const MAX_CHARS = 500

const sent = ref<GuideMessage[]>([])
const learnerId = ref('')
const text = ref('')
const error = ref('')
const notice = ref('')
const busy = ref(false)

const remaining = computed(() => MAX_CHARS - text.value.length)

const nameOf = computed(() => {
  const names = new Map(props.learners.map((entry) => [entry.learner_id, entry.username]))
  return (id: string): string => names.get(id) ?? '已解绑的学习者'
})

async function send(): Promise<void> {
  if (learnerId.value === '' || text.value.trim() === '') return
  error.value = ''
  notice.value = ''
  busy.value = true
  try {
    await sendGuideMessage(learnerId.value, text.value)
    text.value = ''
    sent.value = await loadSentMessages()
    notice.value = '留言已发送，孩子打开留言页就能看到。'
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : '网络异常，请稍后再试'
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  learnerId.value = props.learners[0]?.learner_id ?? ''
  try {
    sent.value = await loadSentMessages()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : '网络异常，请稍后再试'
  }
})

// 学习者列表可能比这个页面晚到：等它到位再把第一位选上。
watch(
  () => props.learners,
  (list) => {
    if (learnerId.value === '' && list.length > 0) learnerId.value = list[0]?.learner_id ?? ''
  },
)
</script>

<template>
  <section>
    <div class="page-title">留言</div>
    <div class="page-sub">给孩子留句话：鼓励、提醒都行。留言单向发出，孩子那边只读。</div>

    <div v-if="error" class="callout bad">
      <span class="ci">❌</span><div>{{ error }}</div>
    </div>
    <div v-if="notice" class="callout ok">
      <span class="ci">✅</span><div>{{ notice }}</div>
    </div>

    <div v-if="learners.length === 0" class="callout tip">
      <span class="ci">💡</span>
      <div>还没有绑定学习者。先到总览页凭 6 位邀请码添加，再回来留言。</div>
    </div>

    <div v-else class="blk">
      <header>✍️ 写留言</header>
      <div class="blk-body form">
        <label>
          <span>发给</span>
          <select v-model="learnerId" class="inp">
            <option v-for="entry in learners" :key="entry.learner_id" :value="entry.learner_id">
              {{ entry.username }}
            </option>
          </select>
        </label>
        <label class="grow">
          <span>留言（最多 {{ MAX_CHARS }} 字）</span>
          <textarea
            v-model="text"
            class="inp note-inp"
            rows="3"
            :maxlength="MAX_CHARS"
            placeholder="如：今天口算进步很快，明天试试凑十法。"
          ></textarea>
        </label>
        <div class="row">
          <button class="btn" type="button" :disabled="busy || text.trim() === ''" @click="send">
            发送
          </button>
          <span class="tiny">还能写 {{ remaining }} 字</span>
        </div>
      </div>
    </div>

    <div class="blk">
      <header>📮 已发送 {{ sent.length }} 条</header>
      <div class="blk-body">
        <p v-if="sent.length === 0" class="dim">还没有发过留言。</p>
        <template v-else>
          <div v-for="message in sent" :key="message.id" class="sent-row">
            <div class="sent-head">
              <b>{{ nameOf(message.learner_id) }}</b>
              <span class="tiny">{{ formatMoment(message.created_at) }}</span>
            </div>
            <p class="sent-text">{{ message.text }}</p>
          </div>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.form { display: flex; flex-direction: column; align-items: flex-start; gap: 0.75rem; }
.form label { display: flex; flex-direction: column; gap: 0.25rem; font-size: var(--meta2); }
.form .inp { min-width: 12rem; }
.form label.grow { width: 100%; }
.note-inp { width: 100%; resize: vertical; line-height: 1.6; }
.sent-row { padding: 0.5rem 0; }
.sent-row + .sent-row { border-top: 1px solid var(--line); }
.sent-head { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: baseline; }
.sent-text { margin: 0.25rem 0 0; white-space: pre-wrap; font-size: var(--meta2); }
</style>
