/** 三档字号（spec 实现决策 14）：挂在 <html data-fs> 上驱动 --kid，并记在 localStorage。 */

export type FontScale = 's' | 'm' | 'l'

const STORAGE_KEY = 'fontSize'

const SCALES: readonly FontScale[] = ['s', 'm', 'l']

export const FONT_OPTIONS: readonly { value: FontScale; label: string }[] = [
  { value: 's', label: '小' },
  { value: 'm', label: '标准' },
  { value: 'l', label: '大' },
]

export function isFontScale(value: string | null): value is FontScale {
  return value !== null && (SCALES as readonly string[]).includes(value)
}

/** 启动时读取；存不下（隐私模式等）就安静用默认档。 */
export function loadFontScale(): FontScale {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (isFontScale(stored)) return stored
  } catch {
    // localStorage 不可用时保持默认档。
  }
  return 'm'
}

export function applyFontScale(scale: FontScale): void {
  document.documentElement.dataset.fs = scale
  try {
    localStorage.setItem(STORAGE_KEY, scale)
  } catch {
    // 存不下只影响刷新后记忆，不影响本次生效。
  }
}
