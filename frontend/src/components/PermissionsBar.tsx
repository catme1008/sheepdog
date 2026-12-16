import { useState } from 'react'
import { desktopApi } from '../api'
import type { PermissionStatus } from '../api'

type Props = {
  permissions: PermissionStatus | null
  onRefresh: () => void
}

export default function PermissionsBar({ permissions, onRefresh }: Props) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  if (!permissions) {
    return (
      <div className="perm-bar">
        <span>正在检测系统权限…</span>
      </div>
    )
  }

  if (!permissions.supported) {
    return (
      <div className="perm-bar warn">
        <span>当前系统不支持桌面驱动。</span>
      </div>
    )
  }

  if (permissions.ready) {
    return (
      <div className="perm-bar ok">
        <span>
          桌面权限已就绪（{permissions.platform}）
        </span>
        <button type="button" className="ghost" onClick={onRefresh}>
          刷新
        </button>
      </div>
    )
  }

  async function prompt(kind: string) {
    setBusy(true)
    setMessage('')
    try {
      const result = await desktopApi.prompt(kind)
      setMessage(result.detail || '已触发系统授权流程，请在系统设置中确认。')
      onRefresh()
    } catch (err) {
      setMessage(err instanceof Error ? err.message : '请求失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="perm-bar warn">
      <div className="perm-copy">
        <strong>桌面操控权限未齐</strong>
        <span>
          {permissions.accessibility.label}:{' '}
          {permissions.accessibility.ok ? '已授权' : permissions.accessibility.detail}
          {' · '}
          {permissions.screen.label}:{' '}
          {permissions.screen.ok ? '已授权' : permissions.screen.detail}
          {permissions.elevation.needed
            ? ` · ${permissions.elevation.detail}`
            : ''}
        </span>
        {message ? <span className="muted">{message}</span> : null}
      </div>
      <div className="row">
        {!permissions.accessibility.ok ? (
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              prompt(
                permissions.platform === 'win32' ? 'elevation' : 'accessibility',
              )
            }
          >
            授权辅助功能
          </button>
        ) : null}
        {!permissions.screen.ok ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => prompt('screen')}
          >
            授权屏幕录制
          </button>
        ) : null}
        <button type="button" className="ghost" onClick={onRefresh}>
          刷新状态
        </button>
      </div>
    </div>
  )
}
