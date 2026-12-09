const STORAGE_KEY = 'learnerId'

/** 匿名学习者 ID：首次打开时在浏览器本地生成，之后沿用，凭它接上之前的答题记录。 */
export function getLearnerId(): string {
  const stored = localStorage.getItem(STORAGE_KEY)
  if (stored !== null) return stored

  const id = newLearnerId()
  localStorage.setItem(STORAGE_KEY, id)
  return id
}

/** 换一位新学习者：只清本地的匿名 ID；服务端按旧 ID 存的记录还在，只是这台浏览器再也找不回它。 */
export function forgetLearner(): void {
  localStorage.removeItem(STORAGE_KEY)
}

/** 匿名 ID 的缩写（前 6 后 4）：侧栏与设置页展示用。 */
export function shortLearnerId(id: string): string {
  return `${id.slice(0, 6)}…${id.slice(-4)}`
}

// 不用 crypto.randomUUID：它在非 HTTPS 的局域网地址下不存在。
function newLearnerId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}
