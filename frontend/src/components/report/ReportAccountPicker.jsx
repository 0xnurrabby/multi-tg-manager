import { accountAge, colorForString, initials } from '../../lib/util'
import { MIN_AGE_OPTIONS, TWOFA_OPTIONS } from '../../lib/report'

function AccountDot({ account }) {
  return (
    <span
      className="w-8 h-8 shrink-0 rounded-full grid place-items-center text-[11px] font-semibold text-ink border border-[color:var(--hairline)]"
      style={{ background: colorForString(account.phone) }}
    >
      {initials(account.first_name, account.last_name)}
    </span>
  )
}

export default function ReportAccountPicker({
  accounts,
  filters,
  onFilters,
  eligible,
  selectedIds,
  onToggle,
  onSelectOldest,
  onSelectAll,
  onClear,
  capacity,
  proxyMode = 'manual',
  disabled = false,
}) {
  const shown = eligible.slice(0, 250)
  const selectedCount = selectedIds.size
  const overCapacity = Number.isFinite(capacity) && selectedCount > capacity

  return (
    <section className="nb-card p-5">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div>
          <div className="micro-label">01 · Accounts</div>
          <h2 className="display-title text-[22px] mt-1">Choose the reporters</h2>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <span className="nb-badge bg-white text-ink">{eligible.length} eligible</span>
          <span className="nb-badge bg-brand-pri text-black">{selectedCount} selected</span>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-4">
        <input
          className="nb-input !py-1.5 text-sm sm:col-span-2"
          value={filters.search}
          onChange={(e) => onFilters({ ...filters, search: e.target.value })}
          placeholder="Search name, phone or @username…"
          disabled={disabled}
        />
        <label className="text-[11px] text-muted">
          Minimum age
          <select
            className="nb-input !py-1.5 text-sm mt-1"
            value={filters.minAgeDays}
            onChange={(e) => onFilters({ ...filters, minAgeDays: Number(e.target.value) })}
            disabled={disabled}
          >
            {MIN_AGE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </label>
        <label className="text-[11px] text-muted">
          Two-step verification
          <select
            className="nb-input !py-1.5 text-sm mt-1"
            value={filters.twofa}
            onChange={(e) => onFilters({ ...filters, twofa: e.target.value })}
            disabled={disabled}
          >
            {TWOFA_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </label>
        <label className="text-[11px] text-muted">
          Batch size
          <input
            type="number"
            min="1"
            max="500"
            className="nb-input !py-1.5 text-sm mt-1"
            value={filters.count}
            onChange={(e) => onFilters({ ...filters, count: Math.max(1, Number(e.target.value) || 1) })}
            disabled={disabled}
          />
        </label>
        <div className="flex items-end gap-2">
          <button
            type="button"
            className="nb-btn !py-1.5 !px-3 text-xs flex-1"
            onClick={() => onSelectOldest(Math.max(1, Number(filters.count) || 1))}
            disabled={disabled || eligible.length === 0}
          >
            Select oldest {Math.max(1, Number(filters.count) || 1)}
          </button>
          <button
            type="button"
            className="nb-btn !py-1.5 !px-3 text-xs"
            onClick={onSelectAll}
            disabled={disabled || eligible.length === 0}
          >
            All
          </button>
          <button
            type="button"
            className="nb-btn !py-1.5 !px-3 text-xs"
            onClick={onClear}
            disabled={disabled || selectedCount === 0}
          >
            Clear
          </button>
        </div>
      </div>

      <div className={'nb-note nb-note-' + (overCapacity ? 'err' : 'info') + ' px-3 py-2 mt-3 text-[11px]'}>
        {proxyMode === 'provider'
          ? 'DataImpulse gateway active — each account gets its own sticky session/IP automatically.'
          : proxyMode === 'provider-missing'
            ? 'DataImpulse gateway selected — save the login/password in the proxy card first.'
            : proxyMode === 'template'
              ? 'Sticky template active — each account gets its own session/IP automatically.'
              : `${capacity} unique proxy line(s) available. Every selected account needs its own IP.`}
        {overCapacity && ` You selected ${selectedCount} accounts, so add ${selectedCount - capacity} more proxy line(s).`}
      </div>

      <div className="mt-3 max-h-[360px] overflow-y-auto pr-1 space-y-1">
        {shown.length === 0 && (
          <div className="text-xs text-muted py-6 text-center">
            No connected accounts match these filters.
          </div>
        )}
        {shown.map((account) => {
          const checked = selectedIds.has(account.id)
          return (
            <label
              key={account.id}
              className={
                'flex items-center gap-2 rounded-xl border px-2.5 py-2 cursor-pointer transition-colors ' +
                (checked
                  ? 'border-[color:var(--hairline)]'
                  : 'border-[color:var(--hairline)] hover:bg-[rgb(var(--ink)/0.025)]')
              }
              style={checked ? { background: 'rgb(var(--accent-sun) / 0.18)' } : undefined}
            >
              <input
                type="checkbox"
                className="shrink-0"
                checked={checked}
                onChange={() => onToggle(account.id)}
                disabled={disabled}
              />
              <AccountDot account={account} />
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-semibold truncate">
                  {`${account.first_name || ''} ${account.last_name || ''}`.trim() || account.phone}
                </div>
                <div className="text-[10px] font-mono text-muted truncate">
                  {account.phone}{account.username ? ` · @${account.username}` : ''}
                </div>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                {accountAge(account) && (
                  <span className="nb-badge bg-white text-ink" title={account.tg_since || account.created_at}>
                    {accountAge(account)}
                  </span>
                )}
                {account.has_2fa
                  ? <span className="nb-badge bg-brand-violet text-black">2FA</span>
                  : <span className="nb-badge bg-white text-ink">no 2FA</span>}
              </div>
            </label>
          )
        })}
      </div>

      {eligible.length > shown.length && (
        <div className="text-[10px] text-muted mt-2">
          Showing the oldest {shown.length} of {eligible.length} eligible accounts. Use search to narrow it down.
        </div>
      )}
    </section>
  )
}
