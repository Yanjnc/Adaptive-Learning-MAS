<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import GuideApp from './GuideApp.vue'
import { learnerAccount, loadLearnerAccount } from './auth'
import { applyFontScale, FONT_OPTIONS, loadFontScale, type FontScale } from './fontScale'
import { ICON_PATHS, type IconName } from './icons'
import { getLearnerId, shortLearnerId } from './learner'
import AnalyticsView from './views/AnalyticsView.vue'
import AuthView from './views/AuthView.vue'
import MessagesView from './views/MessagesView.vue'
import PracticeView from './views/PracticeView.vue'
import SettingsView from './views/SettingsView.vue'
import TasksView from './views/TasksView.vue'

type ViewId = 'practice' | 'analytics' | 'tasks' | 'messages' | 'settings' | 'auth'

interface NavItem {
  id: ViewId
  icon: IconName
  label: string
}

/** 学习者端顶部主导航（#24）：保留原有目的地，设置、账号与指导者端收进账号菜单。 */
const NAV: NavItem[] = [
  { id: 'practice', icon: 'practice', label: '练习' },
  { id: 'analytics', icon: 'analytics', label: '学习分析' },
  { id: 'tasks', icon: 'task', label: '任务' },
  { id: 'messages', icon: 'messages', label: '留言' },
]

const view = ref<ViewId>('practice')
/**
 * 沉浸模式（#13 D3）：`?immersive=1` 直接进录屏视图，隐掉导航与练习页的两块摘要
 * （例题讲解、看板摘要），只留题面/作答/反馈/Tutor 对话。仍以 URL 为准、不落
 * localStorage；账号菜单可切换，切换时同步 URL。
 */
const immersive = ref(new URLSearchParams(window.location.search).get('immersive') === '1')
const fontScale = ref<FontScale>(loadFontScale())
const learnerId = getLearnerId()
const appMode = ref<'learner' | 'guide'>('learner')
const authLabel = computed(() => (learnerAccount.value?.registered ? '我的账号' : '登录 / 注册'))
const identityLabel = computed(() => learnerAccount.value?.username ?? '匿名学习者')

const fontMenuOpen = ref(false)
const accountMenuOpen = ref(false)
const fontMenuEl = ref<HTMLElement | null>(null)
const accountMenuEl = ref<HTMLElement | null>(null)

onMounted(() => {
  applyFontScale(fontScale.value)
  // 会话查询失败不该挡住「打开即练」：吞掉错误后仍按匿名身份渲染。
  void loadLearnerAccount().catch(() => {
    learnerAccount.value = null
  })
  // 指导者会话由 GuideApp 进入时再查，避免每次打开学习者端都发一次 401。
  document.addEventListener('pointerdown', onDocumentPointerDown)
  document.addEventListener('keydown', onDocumentKeyDown)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocumentPointerDown)
  document.removeEventListener('keydown', onDocumentKeyDown)
})

function onDocumentPointerDown(event: PointerEvent): void {
  const target = event.target
  if (!(target instanceof Node)) return
  if (fontMenuOpen.value && !fontMenuEl.value?.contains(target)) fontMenuOpen.value = false
  if (accountMenuOpen.value && !accountMenuEl.value?.contains(target)) accountMenuOpen.value = false
}

function onDocumentKeyDown(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  if (fontMenuOpen.value) {
    fontMenuOpen.value = false
    fontMenuEl.value?.querySelector<HTMLButtonElement>('.tool-btn')?.focus()
  }
  if (accountMenuOpen.value) {
    accountMenuOpen.value = false
    accountMenuEl.value?.querySelector<HTMLButtonElement>('.tool-btn')?.focus()
  }
}

function setFont(scale: FontScale): void {
  fontScale.value = scale
  applyFontScale(scale)
  fontMenuOpen.value = false
}

function go(next: ViewId): void {
  view.value = next
  fontMenuOpen.value = false
  accountMenuOpen.value = false
}

function toggleFontMenu(): void {
  fontMenuOpen.value = !fontMenuOpen.value
  accountMenuOpen.value = false
}

function toggleAccountMenu(): void {
  accountMenuOpen.value = !accountMenuOpen.value
  fontMenuOpen.value = false
}

function setImmersive(on: boolean): void {
  immersive.value = on
  if (on) view.value = 'practice'
  accountMenuOpen.value = false
  const url = new URL(window.location.href)
  if (on) url.searchParams.set('immersive', '1')
  else url.searchParams.delete('immersive')
  try {
    window.history.replaceState(null, '', url)
  } catch {
    // 某些只读环境不允许改写 URL：本次会话内仍按状态生效。
  }
}

function openGuide(): void {
  appMode.value = 'guide'
  fontMenuOpen.value = false
  accountMenuOpen.value = false
}
</script>

<template>
  <GuideApp v-if="appMode === 'guide'" @back="appMode = 'learner'" />
  <div v-else class="app" :class="{ immersive }">
    <header class="site-header">
      <div class="header-inner">
        <button
          class="brand"
          type="button"
          aria-label="数芽 · 返回练习"
          @click="go('practice')"
        >
          <svg aria-hidden="true" width="39" height="39" viewBox="0 0 44 44">
            <path fill="#068676" d="M2 17Q25 15 24 41Q1 42 2 17" />
            <path fill="#23b48d" d="M42 11Q19 11 20 41Q44 39 42 11" />
            <path fill="#ffd05a" d="M15 2Q28 1 23 16Q9 16 15 2" />
            <path
              d="m11 26 11 11 10-14"
              fill="none"
              stroke="white"
              stroke-width="3"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
          <span>数芽</span>
        </button>

        <nav v-if="!immersive" class="site-nav" aria-label="主导航">
          <button
            v-for="item in NAV"
            :key="item.id"
            class="nav-item"
            :class="{ active: view === item.id }"
            type="button"
            :aria-current="view === item.id ? 'page' : undefined"
            @click="go(item.id)"
          >
            <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
              <path :d="ICON_PATHS[item.icon]" />
            </svg>
            <span>{{ item.label }}</span>
          </button>
        </nav>
        <button
          v-else
          class="btn ghost exit-immersive"
          type="button"
          @click="setImmersive(false)"
        >
          退出沉浸
        </button>

        <div class="header-tools">
          <div ref="fontMenuEl" class="menu-wrap">
            <button
              class="tool-btn"
              type="button"
              aria-label="字号"
              aria-haspopup="menu"
              :aria-expanded="fontMenuOpen"
              @click="toggleFontMenu"
            >
              <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.font" />
              </svg>
              <svg class="ic chev" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.down" />
              </svg>
            </button>
            <div v-if="fontMenuOpen" class="menu-pop" role="menu" aria-label="练习字号">
              <div class="menu-title">练习字号</div>
              <div class="seg" role="group" aria-label="字号">
                <button
                  v-for="option in FONT_OPTIONS"
                  :key="option.value"
                  type="button"
                  role="menuitemradio"
                  :aria-checked="fontScale === option.value"
                  :class="{ on: fontScale === option.value }"
                  @click="setFont(option.value)"
                >
                  {{ option.label }}
                </button>
              </div>
            </div>
          </div>

          <div ref="accountMenuEl" class="menu-wrap">
            <button
              class="tool-btn account-btn"
              type="button"
              :aria-label="identityLabel"
              aria-haspopup="menu"
              :aria-expanded="accountMenuOpen"
              @click="toggleAccountMenu"
            >
              <span class="avatar">
                <svg aria-hidden="true" width="26" height="26" viewBox="0 0 44 44">
                  <path fill="#068676" d="M2 17Q25 15 24 41Q1 42 2 17" />
                  <path fill="#23b48d" d="M42 11Q19 11 20 41Q44 39 42 11" />
                  <path fill="#ffd05a" d="M15 2Q28 1 23 16Q9 16 15 2" />
                </svg>
              </span>
              <svg class="ic chev" aria-hidden="true" viewBox="0 0 24 24">
                <path :d="ICON_PATHS.down" />
              </svg>
            </button>
            <div v-if="accountMenuOpen" class="menu-pop account-pop" role="menu">
              <div class="menu-title">
                {{ identityLabel }}
                <span class="tiny">ID：{{ shortLearnerId(learnerId) }}</span>
              </div>
              <button type="button" role="menuitem" @click="go('settings')">
                <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                  <path :d="ICON_PATHS.settings" />
                </svg>
                设置
              </button>
              <button type="button" role="menuitem" @click="go('auth')">
                <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                  <path :d="ICON_PATHS.key" />
                </svg>
                {{ authLabel }}
              </button>
              <button type="button" role="menuitem" @click="openGuide">
                <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                  <path :d="ICON_PATHS.guide" />
                </svg>
                指导者端
              </button>
              <button type="button" role="menuitem" @click="setImmersive(!immersive)">
                <svg class="ic" aria-hidden="true" viewBox="0 0 24 24">
                  <path :d="ICON_PATHS.sparkle" />
                </svg>
                {{ immersive ? '退出沉浸练习' : '沉浸练习' }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </header>

    <main class="main">
      <div class="content" :class="{ 'content-immersive': immersive }">
        <PracticeView
          v-if="view === 'practice'"
          :immersive="immersive"
          @navigate="go($event)"
        />
        <AnalyticsView v-else-if="view === 'analytics'" />
        <TasksView v-else-if="view === 'tasks'" @navigate="go($event)" />
        <MessagesView v-else-if="view === 'messages'" />
        <SettingsView
          v-else-if="view === 'settings'"
          :font-scale="fontScale"
          @set-font="setFont"
          @navigate="go($event)"
        />
        <AuthView v-else-if="view === 'auth'" @navigate="go($event)" />
      </div>
    </main>
  </div>
</template>

<style scoped>
.app { min-height: 100vh; display: flex; flex-direction: column; }

.site-header {
  position: sticky;
  top: 0;
  z-index: 10;
  background: #fff;
  border-bottom: 1px solid var(--line);
}

.header-inner {
  max-width: 73.75rem;
  width: calc(100% - 2.5rem);
  margin: 0 auto;
  min-height: 5rem;
  display: flex;
  align-items: center;
  gap: clamp(1.25rem, 5vw, 5.3125rem);
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 0.5625rem;
  border: none;
  background: none;
  padding: 0;
  min-height: 2.75rem;
  cursor: pointer;
  font-size: 1.46rem;
  font-weight: 800;
  letter-spacing: 0.06em;
  white-space: nowrap;
  color: var(--text);
}

.site-nav { display: flex; align-items: center; gap: 0.5rem; }

.nav-item,
.tool-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.5625rem;
  min-height: 2.75rem;
  min-width: 2.75rem;
  padding: 0 1.0625rem;
  border: none;
  border-radius: 0.75rem;
  background: none;
  color: #506265;
  font-weight: 600;
  font-size: 1rem;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.nav-item:hover,
.tool-btn:hover { background: var(--hover); }
.nav-item.active {
  color: var(--green);
  background: #e0f5ed;
}

.ic {
  width: 1.3125rem;
  height: 1.3125rem;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.85;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.chev { width: 1rem; height: 1rem; }

.header-tools { margin-left: auto; display: flex; align-items: center; gap: 0.75rem; }
.menu-wrap { position: relative; }
.tool-btn { padding: 0 0.5rem; gap: 0.25rem; }

.account-btn { gap: 0.375rem; }
.avatar {
  width: 2.375rem;
  height: 2.375rem;
  border-radius: 50%;
  background: #ffebbd;
  display: grid;
  place-items: center;
  flex: none;
}

.menu-pop {
  position: absolute;
  right: 0;
  top: calc(100% + 0.375rem);
  z-index: 20;
  min-width: 12rem;
  padding: 0.625rem;
  border: 1px solid var(--line);
  border-radius: 1rem;
  background: #fff;
  box-shadow: 0 0.75rem 2rem rgba(9, 47, 56, 0.16);
  display: grid;
  gap: 0.375rem;
}
.menu-title {
  padding: 0.25rem 0.375rem 0.375rem;
  font-size: var(--meta2);
  font-weight: 700;
  color: var(--text);
  display: grid;
  gap: 0.125rem;
}
.account-pop { min-width: 13.5rem; }
.account-pop > button {
  display: flex;
  align-items: center;
  gap: 0.625rem;
  width: 100%;
  min-height: 2.75rem;
  padding: 0 0.625rem;
  border: none;
  border-radius: 0.625rem;
  background: none;
  text-align: left;
  font-size: var(--meta2);
  font-weight: 500;
  cursor: pointer;
}
.account-pop > button:hover { background: var(--hover); }
.account-pop .ic { width: 1.125rem; height: 1.125rem; }

.main { flex: 1; min-width: 0; }
.content {
  max-width: 73.75rem;
  width: calc(100% - 2.5rem);
  margin: 0 auto;
  padding: 1.75rem 0 3.75rem;
}
.content-immersive { max-width: 60rem; }

@media (max-width: 1050px) {
  .header-inner { gap: 1.25rem; }
  .nav-item { padding: 0 0.75rem; }
}

@media (max-width: 880px) {
  .header-inner {
    width: calc(100% - 3rem);
    min-height: 0;
    padding-top: 0.625rem;
    flex-wrap: wrap;
    gap: 0.625rem;
  }
  .site-nav {
    order: 3;
    width: 100%;
    justify-content: space-between;
    gap: 0;
    padding-bottom: 0.5rem;
  }
  .nav-item { padding: 0 0.5rem; font-size: 0.9rem; gap: 0.375rem; }
  .header-tools { gap: 0; }
  .content { padding-top: 1.25rem; }
}

@media (max-width: 580px) {
  .header-inner { width: calc(100% - 2rem); padding-top: 0.375rem; gap: 0.25rem; }
  .brand { font-size: 1.2rem; gap: 0.375rem; }
  .brand svg { width: 2.0625rem; height: 2.0625rem; }
  .avatar { width: 2.125rem; height: 2.125rem; }
  .tool-btn { gap: 0.25rem; padding: 0 0.375rem; }
  .nav-item { font-size: 0.86rem; gap: 0.3125rem; padding: 0 0.4375rem; }
  .nav-item .ic { width: 1.0625rem; height: 1.0625rem; }
  .site-nav { padding-bottom: 0.375rem; }
  .content { width: calc(100% - 2rem); padding-bottom: 3rem; }
  .menu-pop { right: -0.25rem; max-width: calc(100vw - 2rem); }
}

@media (max-width: 370px) {
  .header-inner { width: calc(100% - 1.25rem); }
  .nav-item { padding: 0 0.375rem; }
  .nav-item .ic { display: none; }
  .content { width: calc(100% - 1.25rem); }
}
</style>
