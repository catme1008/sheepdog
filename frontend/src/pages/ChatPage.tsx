import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import {
  authApi,
  chatApi,
  desktopApi,
} from '../api'
import type {
  AgentKind,
  ChatMessage,
  ChatSession,
  PermissionStatus,
  User,
} from '../api'
import PermissionsBar from '../components/PermissionsBar'

type Props = {
  user: User
  onLogout: () => void
}

type ApprovalState = {
  approval_id: string
  prompt?: string
} | null

const AGENT_OPTIONS: { value: AgentKind; label: string }[] = [
  { value: 'claude', label: 'Claude Code' },
  { value: 'codex', label: 'Codex' },
  { value: 'antigravity', label: 'Antigravity' },
  { value: 'desktop', label: '桌面任务' },
]

export default function ChatPage({ user, onLogout }: Props) {
  const [sessions, setSessions] = useState<ChatSession[]>([])
  const [activeId, setActiveId] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [draft, setDraft] = useState('')
  const [agentKind, setAgentKind] = useState<AgentKind>('claude')
  const [running, setRunning] = useState(false)
  const [status, setStatus] = useState('')
  const [streaming, setStreaming] = useState('')
  const [screenshot, setScreenshot] = useState('')
  const [actions, setActions] = useState<Record<string, unknown>[]>([])
  const [approval, setApproval] = useState<ApprovalState>(null)
  const [permissions, setPermissions] = useState<PermissionStatus | null>(null)
  const [error, setError] = useState('')
  const bottomRef = useRef<HTMLDivElement>(null)
  const wsRef = useRef<WebSocket | null>(null)

  const active = useMemo(
    () => sessions.find((s) => s.id === activeId) || null,
    [sessions, activeId],
  )

  async function refreshSessions() {
    const list = await chatApi.listSessions()
    setSessions(list)
    if (!activeId && list.length) {
      setActiveId(list[0].id)
    }
  }

  async function refreshPermissions() {
    try {
      const data = await desktopApi.permissions()
      setPermissions(data)
    } catch {
      setPermissions(null)
    }
  }

  useEffect(() => {
    refreshSessions().catch((err) =>
      setError(err instanceof Error ? err.message : '加载会话失败'),
    )
    refreshPermissions()
  }, [])

  useEffect(() => {
    if (!activeId) {
      setMessages([])
      return
    }
    let cancelled = false
    chatApi
      .getSession(activeId)
      .then((session) => {
        if (cancelled) return
        setMessages(session.messages || [])
        setSessions((prev) =>
          prev.map((s) => (s.id === session.id ? { ...s, ...session } : s)),
        )
      })
      .catch((err) => setError(err instanceof Error ? err.message : '加载失败'))
    return () => {
      cancelled = true
    }
  }, [activeId])

  useEffect(() => {
    if (!activeId) return
    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(
      `${protocol}://${window.location.host}/ws/sessions/${activeId}/`,
    )
    wsRef.current = ws
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data)
      switch (data.type) {
        case 'run_started':
          setRunning(true)
          setStreaming('')
          setStatus('任务开始…')
          break
        case 'run_finished':
          setRunning(false)
          setStatus('')
          if (streaming) {
            setStreaming('')
          }
          break
        case 'assistant_delta':
          setStreaming((prev) => prev + (data.content || ''))
          break
        case 'status':
          setStatus(data.message || '')
          break
        case 'screenshot':
          setScreenshot(data.data_url || '')
          break
        case 'desktop_action':
          setActions((prev) => [...prev.slice(-40), data.action || {}])
          break
        case 'approval_required':
          setApproval({
            approval_id: data.approval_id,
            prompt: data.prompt,
          })
          break
        case 'approval_resolved':
          setApproval(null)
          break
        case 'desktop_status':
          setSessions((prev) =>
            prev.map((s) =>
              s.id === activeId
                ? { ...s, desktop_enabled: Boolean(data.enabled) }
                : s,
            ),
          )
          break
        case 'message':
          setMessages((prev) => [...prev, data.message])
          setStreaming('')
          break
        case 'error':
          setError(data.message || '未知错误')
          break
        default:
          break
      }
    }
    ws.onclose = () => {
      if (wsRef.current === ws) wsRef.current = null
    }
    return () => {
      ws.close()
    }
  }, [activeId])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streaming])

  async function handleCreateSession() {
    setError('')
    try {
      const session = await chatApi.createSession({ agent_kind: agentKind })
      setSessions((prev) => [session, ...prev])
      setActiveId(session.id)
      setMessages([])
      setActions([])
      setScreenshot('')
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败')
    }
  }

  async function handleSend(event: FormEvent) {
    event.preventDefault()
    if (!activeId || !draft.trim() || running) return
    const content = draft.trim()
    setDraft('')
    setError('')
    try {
      const message = await chatApi.sendMessage(activeId, content)
      setMessages((prev) => [...prev, message])
    } catch (err) {
      setError(err instanceof Error ? err.message : '发送失败')
      setDraft(content)
    }
  }

  async function handleToggleDesktop(enabled: boolean) {
    if (!activeId) return
    if (enabled && permissions && !permissions.ready) {
      setError('请先完成系统辅助功能/屏幕录制授权。')
      return
    }
    try {
      const result = await chatApi.toggleDesktop(activeId, enabled)
      setSessions((prev) =>
        prev.map((s) =>
          s.id === activeId
            ? { ...s, desktop_enabled: result.desktop_enabled }
            : s,
        ),
      )
      if (enabled) {
        await desktopApi.pause(false)
      } else {
        await desktopApi.pause(true)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '切换失败')
    }
  }

  async function handleLogout() {
    await authApi.logout().catch(() => undefined)
    onLogout()
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-head">
          <p className="brand">SheepDog</p>
          <p className="muted small">{user.username}</p>
        </div>
        <label className="field">
          新建会话类型
          <select
            value={agentKind}
            onChange={(e) => setAgentKind(e.target.value as AgentKind)}
          >
            {AGENT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="secondary" onClick={handleCreateSession}>
          新建会话
        </button>
        <ul className="session-list">
          {sessions.map((session) => (
            <li key={session.id}>
              <button
                type="button"
                className={session.id === activeId ? 'active' : ''}
                onClick={() => setActiveId(session.id)}
              >
                <span>{session.title || `会话 ${session.id}`}</span>
                <small>{AGENT_OPTIONS.find((a) => a.value === session.agent_kind)?.label}</small>
              </button>
            </li>
          ))}
        </ul>
        <button type="button" className="ghost" onClick={handleLogout}>
          退出登录
        </button>
      </aside>

      <main className="main">
        <PermissionsBar
          permissions={permissions}
          onRefresh={refreshPermissions}
        />

        {active ? (
          <>
            <header className="main-head">
              <div>
                <h1>{active.title || `会话 ${active.id}`}</h1>
                <p className="muted">
                  {
                    AGENT_OPTIONS.find((a) => a.value === active.agent_kind)
                      ?.label
                  }
                  {status ? ` · ${status}` : ''}
                </p>
              </div>
              <div className="head-actions">
                <label className="toggle">
                  <input
                    type="checkbox"
                    checked={active.desktop_enabled}
                    disabled={Boolean(permissions && !permissions.ready)}
                    onChange={(e) => handleToggleDesktop(e.target.checked)}
                  />
                  桌面操控
                </label>
                <button
                  type="button"
                  className="danger"
                  disabled={!running}
                  onClick={() => activeId && chatApi.stop(activeId)}
                >
                  停止
                </button>
              </div>
            </header>

            <div className="workspace">
              <section className="chat-pane">
                <div className="messages">
                  {messages.map((message) => (
                    <article
                      key={message.id}
                      className={`bubble ${message.role}`}
                    >
                      <header>{roleLabel(message.role)}</header>
                      <pre>{message.content}</pre>
                    </article>
                  ))}
                  {streaming ? (
                    <article className="bubble assistant">
                      <header>助手（流式）</header>
                      <pre>{streaming}</pre>
                    </article>
                  ) : null}
                  <div ref={bottomRef} />
                </div>

                {approval ? (
                  <div className="approval">
                    <p>{approval.prompt || 'Agent 请求批准操作'}</p>
                    <div className="row">
                      <button
                        type="button"
                        onClick={() =>
                          activeId &&
                          chatApi
                            .respondApproval(
                              approval.approval_id,
                              activeId,
                              true,
                            )
                            .then(() => setApproval(null))
                        }
                      >
                        批准
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() =>
                          activeId &&
                          chatApi
                            .respondApproval(
                              approval.approval_id,
                              activeId,
                              false,
                            )
                            .then(() => setApproval(null))
                        }
                      >
                        拒绝
                      </button>
                    </div>
                  </div>
                ) : null}

                {error ? <p className="error">{error}</p> : null}

                <form className="composer" onSubmit={handleSend}>
                  <textarea
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    placeholder="输入消息，与本机 Agent 对话或下达桌面任务…"
                    rows={3}
                  />
                  <button type="submit" disabled={running || !draft.trim()}>
                    发送
                  </button>
                </form>
              </section>

              <aside className="desktop-pane">
                <h2>桌面预览</h2>
                {screenshot ? (
                  <img src={screenshot} alt="当前桌面截图" />
                ) : (
                  <div className="placeholder">尚无截图</div>
                )}
                <h3>动作记录</h3>
                <ul className="action-list">
                  {actions.map((action, index) => (
                    <li key={index}>
                      <code>{JSON.stringify(action)}</code>
                    </li>
                  ))}
                </ul>
              </aside>
            </div>
          </>
        ) : (
          <div className="empty">
            <h1>还没有会话</h1>
            <p className="muted">选择 Agent 类型并新建会话开始聊天。</p>
          </div>
        )}
      </main>
    </div>
  )
}

function roleLabel(role: ChatMessage['role']): string {
  switch (role) {
    case 'user':
      return '你'
    case 'assistant':
      return '助手'
    case 'system':
      return '系统'
    case 'tool':
      return '工具'
    default: {
      const _exhaustive: never = role
      return _exhaustive
    }
  }
}
