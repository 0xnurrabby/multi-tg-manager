import { fmtTime } from '../../lib/util'
import { campaignRunLabel } from '../../lib/report'

export default function ReportHistory({
  history,
  cooldowns,
  loading,
  onRefresh,
  onClearCooldown,
  clearingId,
}) {
  return (
    <section className="nb-card p-5">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div>
          <div className="micro-label">06 · Campaign history</div>
          <h2 className="display-title text-[22px] mt-1">Reports you already sent</h2>
        </div>
        <div className="flex items-center gap-2">
          <span className="nb-badge bg-white text-ink">{(history || []).length} campaign(s)</span>
          <button className="nb-btn !py-1 !px-3 text-xs" onClick={onRefresh} disabled={loading}>
            {loading ? 'Loading…' : 'Refresh'}
          </button>
        </div>
      </div>

      <div className="mt-4 rounded-xl border border-[color:var(--hairline)] overflow-hidden">
        <div className="max-h-[300px] overflow-auto">
          <table className="nb-table">
            <thead>
              <tr>
                <th className="whitespace-nowrap">Started</th>
                <th>Target</th>
                <th>Reason</th>
                <th>Status</th>
                <th className="nb-num">Accounts</th>
                <th className="nb-num">Success</th>
                <th className="nb-num">Rate</th>
              </tr>
            </thead>
            <tbody>
              {(history || []).length === 0 && (
                <tr>
                  <td colSpan={7} className="text-center text-xs text-muted py-6">
                    No campaigns yet.
                  </td>
                </tr>
              )}
              {(history || []).map((row) => (
                <tr key={row.id}>
                  <td className="font-mono text-[10px] whitespace-nowrap text-muted">{fmtTime(row.started_at)}</td>
                  <td className="text-[11px] font-mono max-w-[200px] truncate" title={row.target}>
                    {row.target}
                    {row.dry_run && <span className="nb-badge bg-brand-info text-black ml-2">dry</span>}
                  </td>
                  <td className="text-[11px] whitespace-nowrap">{row.reason_label || row.reason}</td>
                  <td>
                    <span className={'nb-badge ' + campaignRunLabel(row.status)}>{row.status}</span>
                  </td>
                  <td className="nb-num font-mono text-[11px]">{row.total}</td>
                  <td className="nb-num font-mono text-[11px]">{row.success}</td>
                  <td className="nb-num font-mono text-[11px]">{row.success_rate}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="flex items-center gap-2 mt-5 flex-wrap">
        <span className="micro-label">Cooling down (24h)</span>
        <span className="nb-badge bg-white text-ink">{(cooldowns || []).length}</span>
        <span className="text-[10px] text-muted ml-auto">
          FloodWait / PeerFlood accounts are never reused until this expires.
        </span>
      </div>

      <div className="mt-2 rounded-xl border border-[color:var(--hairline)] overflow-hidden">
        <div className="max-h-[220px] overflow-auto">
          <table className="nb-table">
            <thead>
              <tr>
                <th>Account</th>
                <th>Until</th>
                <th>Reason</th>
                <th className="nb-num">Left</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(cooldowns || []).length === 0 && (
                <tr>
                  <td colSpan={5} className="text-center text-xs text-muted py-5">
                    No accounts are cooling down.
                  </td>
                </tr>
              )}
              {(cooldowns || []).map((row) => (
                <tr key={row.account_id}>
                  <td className="text-[11px]">
                    <div className="font-medium truncate">{row.name || row.phone}</div>
                    <div className="font-mono text-[10px] text-muted">{row.phone}</div>
                  </td>
                  <td className="font-mono text-[10px] whitespace-nowrap">{fmtTime(row.until)}</td>
                  <td className="font-mono text-[10px]">{row.reason}</td>
                  <td className="nb-num font-mono text-[10px]">{row.remaining_hours}h</td>
                  <td className="text-right">
                    <button
                      className="nb-btn !py-0.5 !px-2 text-[10px]"
                      onClick={() => onClearCooldown(row.account_id)}
                      disabled={clearingId === row.account_id}
                    >
                      {clearingId === row.account_id ? '…' : 'Clear'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  )
}
