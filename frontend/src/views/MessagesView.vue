<script setup lang="ts">
/**
 * 学习者留言页：指导者写给孩子的话，只读（Story 17）。
 *
 * 没有回复框是有意的：孩子想说话就去练习页跟 Tutor 说，那里的一问一答是
 * 另一段对话。这里只是一列「爸妈/老师说过的话」，按时间排。
 */
import { onMounted, ref } from 'vue'

import { fetchMessages, type GuideMessage } from '../api'
import { getLearnerId } from '../learner'
import { formatMoment } from '../time'

const learnerId = getLearnerId()
const messages = ref<GuideMessage[]>([])
const error = ref('')
const loading = ref(true)

onMounted(async () => {
  try {
    messages.value = await fetchMessages(learnerId)
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '加载留言失败'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <section>
    <div class="page-title">留言</div>
    <div class="page-sub">指导者写给你的话。看完就去练吧，练习页可以随时问 Tutor。</div>

    <p v-if="error" class="error">{{ error }}</p>
    <p v-else-if="loading" class="loading">正在加载留言…</p>

    <div v-else-if="messages.length === 0" class="callout tip">
      <span class="ci">💬</span>
      <div>还没有留言。指导者写好之后，这里会出现 TA 想对你说的话。</div>
    </div>

    <template v-else>
      <div v-for="message in messages" :key="message.id" class="blk">
        <header>
          <span>💬 {{ message.guide_name }}</span>
          <span class="tiny">{{ formatMoment(message.created_at) }}</span>
        </header>
        <div class="blk-body">
          <p class="kid note">{{ message.text }}</p>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.note { margin: 0; white-space: pre-wrap; line-height: 1.7; }
</style>
