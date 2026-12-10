/**
 * 任务与留言的时间显示。
 *
 * 后端时间戳一律是 UTC ISO，「什么时候截止」「几点写的」对家长与孩子说的是
 * 本地时间，所以一律按浏览器时区折算——23:30 布置的任务不该显示成第二天。
 */

/** 两位数字：`7` → `07`。 */
function two(value: number): string {
  return String(value).padStart(2, '0')
}

/** `2026-12-31T15:59:59+00:00` → `12月31日 23:59`（本地时区）。 */
export function formatMoment(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return `${date.getMonth() + 1}月${date.getDate()}日 ${two(date.getHours())}:${two(date.getMinutes())}`
}

/**
 * 轨迹与逐条作答用的时间：`12月10日 12:47:58`（本地时区，含秒）。
 *
 * 时间线上同一分钟里常有出题与答疑两行，只到分钟就分不出先后，也就看不出
 * 「答错 → Tutor 兜底」这几百毫秒里发生了什么。学习者端仍用 formatMoment。
 */
export function formatStamp(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return `${date.getMonth() + 1}月${date.getDate()}日 ${two(date.getHours())}:${two(date.getMinutes())}:${two(date.getSeconds())}`
}

/** 同上，只要日期：`12月31日`。 */
export function formatDay(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return `${date.getMonth() + 1}月${date.getDate()}日`
}

/** 截止时间是不是已经过了：过了的任务不再催，只说「已过期」。 */
export function isOverdue(iso: string | null): boolean {
  if (iso === null) return false
  const date = new Date(iso)
  return !Number.isNaN(date.getTime()) && date.getTime() < Date.now()
}
