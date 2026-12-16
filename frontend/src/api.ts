export type User = {
  id: number
  username: string
  is_staff: boolean
}

export type AgentKind = 'codex' | 'claude' | 'antigravity' | 'desktop'

export type ChatMessage = {
  id: number
  role: 'user' | 'assistant' | 'system' | 'tool'
  content: string
  metadata: Record<string, unknown>
  created_at: string
}

export type ChatSession = {
  id: number
  title: string
  agent_kind: AgentKind
  external_session_id: string
  working_directory: string
  desktop_enabled: boolean
  created_at: string
  updated_at: string
  message_count?: number
  messages?: ChatMessage[]
}

export type PermissionStatus = {
  platform: string
  supported: boolean
  accessibility: { ok: boolean; label: string; detail: string }
  screen: { ok: boolean; label: string; detail: string }
  input: { ok: boolean; label: string; detail: string }
  elevation: { needed: boolean; detail: string }
  ready: boolean
}

function getCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`))
  return match ? decodeURIComponent(match[1]) : null
}

async function ensureCsrf(): Promise<string> {
  const existing = getCookie('csrftoken')
  if (existing) return existing
  const res = await fetch('/api/auth/csrf/', { credentials: 'include' })
  if (!res.ok) throw new Error('无法获取 CSRF token')
  const data = await res.json()
  return data.csrfToken as string
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const method = (options.method || 'GET').toUpperCase()
  const headers = new Headers(options.headers || {})
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json')
  }
  if (method !== 'GET' && method !== 'HEAD') {
    const csrf = await ensureCsrf()
    headers.set('X-CSRFToken', csrf)
  }
  const res = await fetch(path, {
    ...options,
    headers,
    credentials: 'include',
  })
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const detail =
      typeof data.detail === 'string'
        ? data.detail
        : Array.isArray(data.detail)
          ? data.detail.join(', ')
          : `请求失败 (${res.status})`
    throw new Error(detail)
  }
  return data as T
}

export const authApi = {
  me: () => api<{ user: User }>('/api/auth/me/'),
  login: (username: string, password: string) =>
    api<{ user: User }>('/api/auth/login/', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: () => api<{ ok: boolean }>('/api/auth/logout/', { method: 'POST' }),
}

export const chatApi = {
  listSessions: () => api<ChatSession[]>('/api/chat/sessions/'),
  createSession: (payload: {
    agent_kind: AgentKind
    title?: string
    working_directory?: string
  }) =>
    api<ChatSession>('/api/chat/sessions/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getSession: (id: number) =>
    api<ChatSession>(`/api/chat/sessions/${id}/`),
  deleteSession: (id: number) =>
    api<void>(`/api/chat/sessions/${id}/`, { method: 'DELETE' }),
  sendMessage: (id: number, content: string) =>
    api<ChatMessage>(`/api/chat/sessions/${id}/messages/`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    }),
  toggleDesktop: (id: number, enabled: boolean) =>
    api<{ desktop_enabled: boolean }>(`/api/chat/sessions/${id}/desktop/`, {
      method: 'POST',
      body: JSON.stringify({ enabled }),
    }),
  stop: (id: number) =>
    api<{ ok: boolean }>(`/api/chat/sessions/${id}/stop/`, { method: 'POST' }),
  respondApproval: (approvalId: string, sessionId: number, approved: boolean) =>
    api<{ ok: boolean }>(`/api/chat/approvals/${approvalId}/`, {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId, approved }),
    }),
}

export const desktopApi = {
  permissions: () => api<PermissionStatus>('/api/desktop/permissions/'),
  prompt: (kind: string) =>
    api<{ ok: boolean; detail?: string }>('/api/desktop/permissions/prompt/', {
      method: 'POST',
      body: JSON.stringify({ kind }),
    }),
  pause: (paused: boolean) =>
    api<{ paused: boolean; enabled: boolean }>('/api/desktop/pause/', {
      method: 'POST',
      body: JSON.stringify({ paused }),
    }),
  pauseStatus: () =>
    api<{ paused: boolean; enabled: boolean }>('/api/desktop/pause/'),
}
