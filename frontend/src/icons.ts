/** 手写 SVG 图标路径（24×24 描边风格），来源为 #23 原型方案 A。 */

export const ICON_PATHS = {
  practice: 'M4 16 16 4Q18 2 20 4T20 8L8 20 3 21Z M14 6l4 4M4 16l4 4',
  analytics: 'M4 19V11h3v8zM11 19V4h3v15zM18 19V8h3v11z',
  task: 'M9 5H5Q4 5 4 7v12q0 2 2 2h12q2 0 2-2V7q0-2-2-2h-3M9 3h6v4H9zM8 14l3 3 5-6',
  messages: 'M4 18Q2 16 2 12a10 9 0 1 1 7 8.6L3 22Z M8 12h.1m3.9 0h.1m3.9 0h.1',
  down: 'm6 9 6 6 6-6',
  left: 'm15 6-6 6 6 6',
  arrow: 'M3 12h17m-7-7 7 7-7 7',
  enter: 'M20 5v10H4m6-6-6 6 6 6',
  level: 'M4 19v-4m7 4V9m7 10V4',
  book: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5Q17 3 12 6v14',
  lamp: 'M9 17C9 13 5 13 5 9a7 7 0 1 1 14 0c0 4-4 4-4 8zM10 21h4',
  check: 'M4 12l5 5L20 6',
  font: 'M2 19 8 5l6 14M4 15h8m3-4h7m-3.5 0v8',
  send: 'm5 11 7-7 7 7M12 5v15',
  cross: 'M6 6l12 12M6 18 18 6',
  settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12a7 7 0 0 0-.1-1l2-1.5-2-3.5-2.4 1a7 7 0 0 0-1.7-1L14.5 3h-5L9.2 6a7 7 0 0 0-1.7 1L5.1 6 3 9.5 5.1 11a7 7 0 0 0 0 2L3 14.5 5.1 18l2.4-1a7 7 0 0 0 1.7 1l.3 3h5l.3-3a7 7 0 0 0 1.7-1l2.4 1 2-3.5-2-1.5a7 7 0 0 0 .1-1z',
  key: 'M15 7a4 4 0 1 1-3.9 5H3v3h3v3h4v-3h1.1A4 4 0 0 0 15 7z',
  guide: 'M12 3 3 8l9 5 9-5-9-5zM7 11v5c0 1.7 2.2 3 5 3s5-1.3 5-3v-5',
} as const

export type IconName = keyof typeof ICON_PATHS
