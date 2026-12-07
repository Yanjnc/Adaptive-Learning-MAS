const STORAGE_KEY = 'learnerId'

/** 匿名学习者 ID：首次打开时在浏览器本地生成，之后沿用，凭它接上之前的答题记录。 */
export function getLearnerId(): string {
  const stored = localStorage.getItem(STORAGE_KEY)
  if (stored !== null) return stored

  const id = newLearnerId()
  localStorage.setItem(STORAGE_KEY, id)
  return id
}

// 不用 crypto.randomUUID：它在非 HTTPS 的局域网地址下不存在。
function newLearnerId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}
