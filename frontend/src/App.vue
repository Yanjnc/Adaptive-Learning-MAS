<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import GuideApp from './GuideApp.vue'
import { learnerAccount, loadLearnerAccount } from './auth'
import { applyFontScale, FONT_OPTIONS, loadFontScale, type FontScale } from './fontScale'
import { getLearnerId, shortLearnerId } from './learner'
import AnalyticsView from './views/AnalyticsView.vue'
import AuthView from './views/AuthView.vue'
import PracticeView from './views/PracticeView.vue'
import SettingsView from './views/SettingsView.vue'

type ViewId = 'practice' | 'analytics' | 'tasks' | 'messages' | 'settings' | 'auth'

interface NavItem {
  id: ViewId
  icon: string
  label: string
  phase?: string
}

/** 学习者端侧栏（spec 实现决策 14）：任务/留言/登录注册属完整范围，先占位标明。 */
const NAV: NavItem[] = [
  { id: 'practice', icon: '✏️', label: '练习' },
  { id: 'analytics', icon: '📊', label: '学习分析' },
  { id: 'tasks', icon: '✅', label: '任务', phase: '完整范围' },
  { id: 'messages', icon: '💬', label: '留言', phase: '完整范围' },
  { id: 'settings', icon: '⚙️', label: '设置' },
  { id: 'auth', icon: '🔑', label: '登录 / 注册' },
]

const TITLES: Record<ViewId, string> = {
  practice: '练习',
  analytics: '学习分析',
  tasks: '任务',
  messages: '留言',
  settings: '设置',
  auth: '账号',
}

const PLACEHOLDERS: Partial<Record<ViewId, { issue: string; note: string }>> = {
  tasks: { issue: '#7', note: '指导者布置的学习任务与完成进度，完整范围交付。' },
  messages: { issue: '#7', note: '收到指导者的留言（只读），完整范围交付。' },
}

const view = ref<ViewId>('practice')
const collapsed = ref(false)
const fontScale = ref<FontScale>(loadFontScale())
const learnerId = getLearnerId()
const appMode = ref<'learner' | 'guide'>('learner')
const authLabel = computed(() => (learnerAccount.value?.registered ? '我的账号' : '登录 / 注册'))
const identityLabel = computed(() => learnerAccount.value?.username ?? '匿名学习者')

onMounted(() => {
  applyFontScale(fontScale.value)
  // 会话查询失败不该挡住「打开即练」：吞掉错误后仍按匿名身份渲染。
  void loadLearnerAccount().catch(() => {
    learnerAccount.value = null
  })
  // 指导者会话由 GuideApp 进入时再查，避免每次打开学习者端都发一次 401。
})

function setFont(scale: FontScale): void {
  fontScale.value = scale
  applyFontScale(scale)
}
</script>

<template>
  <GuideApp v-if="appMode === 'guide'" @back="appMode = 'learner'" />
  <div v-else class="app" :class="{ collapsed }">
    <aside class="sidebar">
      <button class="side-ident" type="button" @click="view = 'settings'">
        <span class="avatar">🙂</span>
        <span class="side-label side-text">
          <b>{{ identityLabel }}</b><br />
          <span class="tiny">点击进入设置</span>
        </span>
      </button>
      <nav class="side-nav">
        <button
          v-for="item in NAV"
          :key="item.id"
          class="side-item"
          :class="{ active: view === item.id }"
          type="button"
          :aria-current="view === item.id ? 'page' : undefined"
          @click="view = item.id"
        >
          <span class="ic">{{ item.icon }}</span>
          <span class="side-label side-text">
            {{ item.id === 'auth' ? authLabel : item.label }}
          </span>
          <span v-if="item.phase" class="phase side-label side-text">{{ item.phase }}</span>
        </button>
      </nav>
      <div class="side-foot">
        <span class="tiny side-label side-text">ID：{{ shortLearnerId(learnerId) }}</span>
        <button
          class="side-guide side-label side-text"
          type="button"
          title="指导者端"
          @click="appMode = 'guide'"
        >
          👩‍🏫 指导者端
        </button>
      </div>
    </aside>

    <main class="main">
      <header class="topbar">
        <button class="icon-btn" type="button" title="收起/展开侧栏" @click="collapsed = !collapsed">☰</button>
        <h1>{{ TITLES[view] }}</h1>
        <div class="spacer"></div>
        <div class="seg" role="group" aria-label="字号">
          <button
            v-for="option in FONT_OPTIONS"
            :key="option.value"
            type="button"
            :class="{ on: fontScale === option.value }"
            @click="setFont(option.value)"
          >
            {{ option.label }}
          </button>
        </div>
      </header>

      <div class="content">
        <PracticeView v-if="view === 'practice'" @navigate="view = $event" />
        <AnalyticsView v-else-if="view === 'analytics'" />
        <SettingsView
          v-else-if="view === 'settings'"
          :font-scale="fontScale"
          @set-font="setFont"
          @navigate="view = $event"
        />
        <AuthView v-else-if="view === 'auth'" @navigate="view = $event" />
        <section v-else class="placeholder">
          <div class="page-title">{{ TITLES[view] }}</div>
          <div class="callout tip">
            <span class="ci">💡</span>
            <div>
              {{ PLACEHOLDERS[view]?.note }}（对应 issue {{ PLACEHOLDERS[view]?.issue }}）
            </div>
          </div>
        </section>
      </div>
    </main>
  </div>
</template>

<style scoped>
.app { display: flex; min-height: 100vh; }

.sidebar {
  width: 14.5rem;
  flex: none;
  /* 钉在视口内、自己滚动：页面再长，导航与页脚也不跟着内容跑出首屏。 */
  position: sticky;
  top: 0;
  height: 100vh;
  overflow-y: auto;
  background: var(--panel);
  border-right: 1px solid var(--line);
  padding: 0.75rem 0.5rem;
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
  white-space: nowrap;
  transition: width 0.15s ease;
}

.app.collapsed .sidebar { width: 3.5rem; }
.app.collapsed .side-label { display: none; }

.side-ident {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.375rem 0.5rem;
  margin-bottom: 0.5rem;
  cursor: pointer;
  border: none;
  border-radius: var(--r);
  background: none;
  color: inherit;
  text-align: left;
}
.side-ident:hover { background: var(--hover); }
.side-ident b { font-size: var(--meta2); font-weight: 600; }

.avatar {
  width: 1.75rem;
  height: 1.75rem;
  flex: none;
  border-radius: var(--r);
  background: #fff;
  border: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1rem;
}

.side-nav { display: flex; flex-direction: column; gap: 0.125rem; }

.side-item {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.375rem 0.5rem;
  border: none;
  border-radius: var(--r);
  background: none;
  text-align: left;
  cursor: pointer;
  font-size: var(--meta2);
  color: var(--text);
  min-height: 2.75rem; /* 触控目标 ≥44px */
}
.side-item:hover { background: var(--hover); }
.side-item.active { background: var(--hover); font-weight: 600; }
.side-item .ic { width: 1.25rem; text-align: center; flex: none; }
.side-item .phase { margin-left: auto; font-size: 0.6875rem; color: var(--text3); }

.side-foot { margin-top: auto; border-top: 1px solid var(--line); padding-top: 0.5rem; }
.side-guide {
  display: block; width: 100%; text-align: left; min-height: 2.75rem;
  border: none; border-radius: var(--r); background: none; color: var(--text);
  font-size: var(--meta2); cursor: pointer; padding: 0.375rem 0.5rem;
}
.side-guide:hover { background: var(--hover); }

.main { flex: 1; min-width: 0; display: flex; flex-direction: column; }

.topbar {
  display: flex;
  align-items: center;
  gap: 0.625rem;
  padding: 0.625rem 1.125rem;
  border-bottom: 1px solid var(--line);
  position: sticky;
  top: 0;
  background: var(--bg);
  z-index: 5;
}
.topbar h1 { font-size: 1rem; font-weight: 600; margin: 0; }
.spacer { flex: 1; }

.icon-btn {
  border: none;
  background: none;
  font-size: 1rem;
  cursor: pointer;
  color: var(--text2);
  padding: 0.25rem 0.5rem;
  border-radius: var(--r);
  min-height: 2.75rem;
  min-width: 2.75rem;
}
.icon-btn:hover { background: var(--hover); }

.content { padding: 1.125rem 1.75rem 3.75rem; max-width: 66.25rem; width: 100%; margin: 0 auto; }

/* 移动端地基（spec 实现决策 14）：768px 以下侧栏收成图标栏，只打地基。 */
@media (max-width: 768px) {
  .app:not(.collapsed) .sidebar { width: 3.5rem; }
  .app:not(.collapsed) .side-label { display: none; }
  .content { padding: 0.875rem 0.875rem 3.75rem; }
}
</style>
