import { splitProxyLines } from '../../lib/report'

export default function ReportProxyCard({
  proxies,
  onProxies,
  template,
  onTemplate,
  capacity,
  selectedCount,
  tests,
  testing,
  onTest,
  disabled = false,
}) {
  const lines = splitProxyLines(proxies)
  const okCount = (tests || []).filter((row) => row.ok).length
  const overCapacity = Number.isFinite(capacity) && selectedCount > capacity

  return (
    <section className="nb-card p-5">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div>
          <div className="micro-label">03 · Proxies</div>
          <h2 className="display-title text-[22px] mt-1">One IP per account</h2>
        </div>
        <span className={'nb-badge ' + (overCapacity ? 'bg-brand-err text-black' : 'bg-brand-ok text-black')}>
          {Number.isFinite(capacity) ? `${capacity} / ${selectedCount} proxies` : 'unlimited'}
        </span>
      </div>

      <label className="block text-[11px] text-muted mt-4">
        Proxy pool (one per line)
        <textarea
          className="nb-input !py-2 text-sm mt-1 font-mono"
          rows={5}
          value={proxies}
          onChange={(e) => onProxies(e.target.value)}
          placeholder={'http://LOGIN__sessid.1:PASSWORD@gw.dataimpulse.com:823\nhttp://LOGIN__sessid.2:PASSWORD@gw.dataimpulse.com:823'}
          disabled={disabled}
        />
      </label>

      <label className="block text-[11px] text-muted mt-3">
        Sticky session template (optional)
        <input
          className="nb-input !py-1.5 text-sm mt-1 font-mono"
          value={template}
          onChange={(e) => onTemplate(e.target.value)}
          placeholder="http://LOGIN__sessid.{id}:PASSWORD@gw.dataimpulse.com:823"
          disabled={disabled}
        />
      </label>
      <div className="text-[10px] text-muted mt-1">
        DataImpulse: append <code>__sessid.{'{id}'}</code> to your dashboard login,
        use port <b>823</b> for HTTP or <b>824</b> for SOCKS5. <code>{'{id}'}</code> /{' '}
        <code>{'{session}'}</code> become a unique session per account. Do not type
        <code>user:pass</code> literally — use the real login/password from the dashboard.
      </div>

      <div className="flex items-center gap-2 mt-3 flex-wrap">
        <button
          type="button"
          className="nb-btn !py-1.5 !px-3 text-xs"
          onClick={onTest}
          disabled={disabled || testing || (!lines.length && !template.trim())}
        >
          {testing ? 'Testing…' : 'Test proxy & check IP'}
        </button>
        <span className="text-[10px] text-muted">
          {lines.length} line(s){lines.length > 20 ? ' · tests first 20' : ''}
        </span>
        {tests?.length > 0 && (
          <span className="nb-badge bg-brand-ok text-black ml-auto">{okCount}/{tests.length} online</span>
        )}
      </div>

      {tests?.length > 0 && (
        <div className="mt-3 max-h-44 overflow-y-auto pr-1 space-y-1">
          {tests.map((row, index) => (
            <div key={index} className="nb-card-sm px-2.5 py-1.5 text-[11px] flex items-center gap-2">
              <span className={'w-2 h-2 rounded-full shrink-0 ' + (row.ok ? 'bg-brand-ok' : 'bg-brand-err')} />
              <span className="font-mono truncate flex-1">{row.line}</span>
              {row.ok
                ? <span className="font-mono text-ink shrink-0">{row.ip}</span>
                : <span className="text-brand-err truncate max-w-[45%]" title={row.error}>{row.error || 'failed'}</span>}
              <span className="text-muted font-mono shrink-0">{row.ms}ms</span>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
