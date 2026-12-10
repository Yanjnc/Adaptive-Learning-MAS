/**
 * 同源 JSON 请求的小封装：两端共用一套错误形状。
 *
 * 非 2xx 一律抛 `ApiError`，正文取后端 `detail`（中文，直接能给孩子或家长看）；
 * 网关一类返回非 JSON 错误体时退回通用提示。Cookie 由浏览器随同源请求带上，
 * 前端不自己判断身份。
 */

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

interface ApiOptions {
  method?: string
  body?: unknown
  headers?: Record<string, string>
}

export async function apiRequest<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const response = await fetch(path, {
    method: options.method ?? 'GET',
    credentials: 'same-origin',
    headers:
      options.body === undefined
        ? options.headers
        : { 'Content-Type': 'application/json', ...options.headers },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!response.ok) throw new ApiError(response.status, await errorDetail(response))
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

async function errorDetail(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: unknown }
    if (typeof payload.detail === 'string') return payload.detail
  } catch {
    // 非 JSON 错误体（网关 502 一类）保留下面的通用提示。
  }
  return `请求失败（${response.status}）`
}
