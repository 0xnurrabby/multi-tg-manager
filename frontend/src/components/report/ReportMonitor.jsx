import { useEffect, useRef } from 'react'
import { fmtTime } from '../../lib/util'
import { campaignRunLabel, reportStatus } from '../../lib/report'

function Stat({ label, value, tone = 'text-ink' }) {
  return (
    <div className="nb-card-sm px-3 py-2">
      <div className="micro-label !text-[9px]">{label}</div>
      <div className={'font-mono text-[17px] mt-0.5 ' + tone}>{value}</div>
    </div>
  )
}

export default function ReportMonitor({ run, busy, onPause, onResume, onStop }) {
  const listRef = useRef(null)
  const stickRef = useRef(true)

  useEffect(() => {
    const el = listRef.current
    if (el && stickRef.current) el.scrollTop = el.scrollHeight
  }, [run?.logs?.length])

  function onScroll() {
    const el = listRef.current
    if (!el) return
    stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60
  }

  if (!run) {
    return (
      <section className="nb-card p-5">
        <div className="micro-label">04 · Live monitor</div>
        <h2 className="display-title text-[22px] mt-1">Nothing running</h2>
        <div className="empty-state !py-8">
          <span className="empty-icon">◎</span>
          <div className="empty-title">Ready when you are</div>
          <div className="text-sm max-w-[48ch]">
            Pick accounts, a target and a proxy pool, then press <b>Start report</b>.
            Every result is logged here and saved to campaign history.
          </div>
        </div>
      </section>
    )
  }

  const total = run.total || 0
  const completed = run.completed || 0
  const pct = total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : 0
  const active = run.status === 'running' || run.status === 'paused'
  const logs = run.logs || []

  return (
    <section className="nb-card p-5">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <div className="micro-label">04 · Live monitor</div>
          <h2 className="display-title text-[22px] mt-1 truncate">{run.target}</h2>
          <div className="text-[11px] text-muted mt-1">
            {run.reason_label || run.reason} · started {fmtTime(run.started_at)}
            {run.finished_at ? ` · finished ${fmtTime(run.finished_at)}` : ''}
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {run.dry_run && <span className="nb-badge bg-brand-info text-black">dry run</span>}
          <span className={'nb-badge ' + campaignRunLabel(run.status)}>{run.status}</span>
          {run.status === 'paused' && (
            <button className="nb-btn-ok !py-1 !px-3 text-xs" onClick={onResume} disabled={busy}>
              Resume
            </button>
          )}
          {run.status === 'running' && (
            <button className="nb-btn !py-1 !px-3 text-xs" onClick={onPause} disabled={busy}>
              Pause
            </button>
          )}
          {active && (
            <button className="nb-btn-err !py-1 !px-3 text-xs" onClick={onStop} disabled={busy}>
              Emergency stop
            </button>
          )}
        </div>
      </div>

      <div className="h-2 rounded-full bg-[rgb(var(--ink)/0.06)] overflow-hidden mt-4">
        <div
          className={
            'h-full transition-all duration-300 ' +
            (run.breaker ? 'bg-brand-err' : run.status === 'completed' ? 'bg-brand-ok' : 'bg-ink')
          }
          style={{ width: `${pct}%` }}
        />
      </div>

      <div className="flex items-center gap-2 mt-2 flex-wrap text-[11px]">
        <span className="font-mono">{completed}/{total || '—'} ({pct}%)</span>
        <span className="text-muted">·</span>
        <span>concurrency {run.concurrency}</span>
        <span className="text-muted">·</span>
        <span>jitter {Math.round(run.delay_min)}–{Math.round(run.delay_max)}s</span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2 mt-4">
        <Stat label="Total" value={total} />
        <Stat label="Completed" value={completed} />
        <Stat label="Success" value={run.success || 0} tone="text-brand-ok" />
        <Stat label="Failed" value={run.failed || 0} tone="text-brand-err" />
        <Stat label="Skipped" value={run.skipped || 0} tone="text-brand-warn" />
        <Stat label="Cooling" value={run.cooling || 0} tone="text-brand-warn" />
      </div>

      {run.breaker && (
        <div className="nb-note nb-note-err px-3 py-2 mt-3 text-sm">
          <b>Circuit breaker tripped.</b> 3 accounts failed or hit a rate limit in a row.
          The queue is paused — check the proxy pool, then press <b>Resume</b>.
        </div>
      )}
      {run.error && (
        <div className="nb-note nb-note-err px-3 py-2 mt-3 text-sm">{run.error}</div>
      )}
      {run.status === 'paused' && !run.breaker && (
        <div className="nb-note nb-note-warn px-3 py-2 mt-3 text-sm">
          Paused. Active accounts finish their current step; no new account starts until you resume.
        </div>
      )}

      <div className="mt-4 flex items-center gap-2">
        <span className="micro-label">Log</span>
        <span className="text-[10px] text-muted ml-auto">{logs.length} row(s)</span>
      </div>

      <div className="mt-1 rounded-xl border border-[color:var(--hairline)] overflow-hidden">
        <div className="max-h-[380px] overflow-auto" ref={listRef} onScroll={onScroll}>
          <table className="nb-table">
            <thead>
              <tr>
                <th className="whitespace-nowrap">Time</th>
                <th>Account</th>
                <th>Proxy IP</th>
                <th>Target</th>
                <th>Status</th>
                <th>API response / detail</th>
              </tr>
            </thead>
            <tbody>
              {logs.length === 0 && (
                <tr>
                  <td colSpan={6} className="text-center text-xs text-muted py-6">
                    Waiting for the first account…
                  </td>
                </tr>
              )}
              {logs.map((row, index) => {
                const tone = reportStatus(row.status)
                return (
                  <tr key={index}>
                    <td className="font-mono text-[10px] whitespace-nowrap text-muted">{fmtTime(row.ts)}</td>
                    <td className="text-[11px] max-w-[170px]">
                      <div className="font-medium truncate">{row.name || row.phone}</div>
                      <div className="font-mono text-[10px] text-muted truncate">{row.phone}</div>
                    </td>
                    <td className="font-mono text-[10px] whitespace-nowrap">
                      {row.proxy_ip || <span className="text-muted">—</span>}
                    </td>
                    <td className="text-[10px] font-mono max-w-[130px] truncate" title={row.target}>
                      {row.target}
                    </td>
                    <td>
                      <span className={'nb-badge ' + tone.badge}>{tone.label}</span>
                    </td>
                    <td className="text-[10px] max-w-[300px]">
                      <div className="truncate" title={row.detail}>{row.detail}</div>
                      {row.response && (
                        <div className="text-muted font-mono truncate" title={row.response}>{row.response}</div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {run.status === 'completed' && (
        <div className="nb-note nb-note-ok px-3 py-2 mt-3 text-sm">
          {run.dry_run ? 'Dry run finished — no reports were sent. ' : 'Campaign finished. '}
          {run.success} {run.dry_run ? 'warm-up(s)' : 'reported'}, {run.failed} failed, {run.skipped} skipped,
          {` ${run.cooling} cooling down.`}
        </div>
      )}
      {run.status === 'stopped' && (
        <div className="nb-note nb-note-warn px-3 py-2 mt-3 text-sm">
          Stopped. Remaining accounts were skipped and the campaign is saved in history.
        </div>
      )}
    </section>
  )
}
