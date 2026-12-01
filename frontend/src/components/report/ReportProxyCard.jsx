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
  useProvider,
  onUseProvider,
  provider,
  providerForm,
  onProviderForm,
  onSaveProvider,
  onTestProvider,
  providerSaving,
  providerTesting,
  providerTest,
  disabled = false,
}) {
  const lines = splitProxyLines(proxies)
  const okCount = (tests || []).filter((row) => row.ok).length
  const overCapacity = !useProvider && Number.isFinite(capacity) && selectedCount > capacity
  const configured = !!provider?.has_password && !!provider?.login

  function setField(key, value) {
    onProviderForm({ ...providerForm, [key]: value })
  }

  return (
    <section className="nb-card p-5">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div>
          <div className="micro-label">03 · Proxies</div>
          <h2 className="display-title text-[22px] mt-1">One IP per account</h2>
        </div>
        <span
          className={
            'nb-badge ' +
            (useProvider
              ? (configured ? 'bg-brand-ok text-black' : 'bg-brand-err text-black')
              : (overCapacity ? 'bg-brand-err text-black' : 'bg-brand-ok text-black'))
          }
        >
          {useProvider
            ? (configured ? 'gateway ready' : 'not configured')
            : (Number.isFinite(capacity) ? `${capacity} / ${selectedCount} proxies` : 'unlimited')}
        </span>
      </div>

      <div className="flex gap-1 mt-4">
        <button
          type="button"
          className={'nb-tab flex-1 ' + (!useProvider ? 'nb-tab-active' : '')}
          onClick={() => onUseProvider(false)}
          disabled={disabled}
        >
          Manual proxies
        </button>
        <button
          type="button"
          className={'nb-tab flex-1 ' + (useProvider ? 'nb-tab-active' : '')}
          onClick={() => onUseProvider(true)}
          disabled={disabled}
        >
          DataImpulse gateway
        </button>
      </div>

      {useProvider ? (
        <div className="mt-4">
          <div className="grid grid-cols-2 gap-2">
            <label className="text-[10px] text-muted col-span-2">
              Gateway host
              <input
                className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                value={providerForm.host}
                onChange={(e) => setField('host', e.target.value)}
                placeholder="gw.dataimpulse.com"
                disabled={disabled || providerSaving}
              />
            </label>
            <label className="text-[10px] text-muted">
              Port
              <input
                type="number"
                className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                value={providerForm.port}
                onChange={(e) => setField('port', Number(e.target.value))}
                disabled={disabled || providerSaving}
              />
            </label>
            <label className="text-[10px] text-muted">
              Protocol
              <select
                className="nb-input !py-1 text-[11px] mt-0.5"
                value={providerForm.protocol}
                onChange={(e) => {
                  const protocol = e.target.value
                  onProviderForm({
                    ...providerForm,
                    protocol,
                    port: protocol === 'socks5' ? 824 : 823,
                  })
                }}
                disabled={disabled || providerSaving}
              >
                <option value="http">HTTP / HTTPS (823)</option>
                <option value="socks5">SOCKS5 (824)</option>
              </select>
            </label>
            <label className="text-[10px] text-muted col-span-2">
              Provider login
              <input
                className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                value={providerForm.login}
                onChange={(e) => setField('login', e.target.value)}
                placeholder="48343f1e8241c06a774e"
                disabled={disabled || providerSaving}
              />
            </label>
            <label className="text-[10px] text-muted col-span-2">
              Password {provider?.has_password ? '· stored (blank keeps it)' : ''}
              <input
                type="password"
                className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                value={providerForm.password}
                onChange={(e) => setField('password', e.target.value)}
                placeholder={provider?.has_password ? '•••••••• (unchanged)' : 'DataImpulse password'}
                disabled={disabled || providerSaving}
              />
            </label>
            <label className="text-[10px] text-muted col-span-2">
              Country targeting (optional)
              <input
                className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                value={providerForm.country}
                onChange={(e) => setField('country', e.target.value)}
                placeholder="bd / in / pk — blank = provider default"
                disabled={disabled || providerSaving}
              />
            </label>
          </div>

          <div className="flex items-center gap-2 mt-2 flex-wrap">
            <button
              type="button"
              className="nb-btn !py-1.5 !px-3 text-xs"
              onClick={onSaveProvider}
              disabled={disabled || providerSaving}
            >
              {providerSaving ? 'Saving…' : 'Save gateway'}
            </button>
            <button
              type="button"
              className="nb-btn !py-1.5 !px-3 text-xs"
              onClick={onTestProvider}
              disabled={disabled || providerTesting || !configured}
            >
              {providerTesting ? 'Testing…' : 'Test gateway & check IP'}
            </button>
            {configured && <span className="nb-badge bg-brand-ok text-black">configured</span>}
          </div>

          {providerTest && (
            <div className="nb-card-sm px-2.5 py-1.5 text-[11px] mt-2 flex items-center gap-2">
              <span className={'w-2 h-2 rounded-full shrink-0 ' + (providerTest.ok ? 'bg-brand-ok' : 'bg-brand-err')} />
              <span className="font-mono truncate flex-1">{providerTest.line}</span>
              {providerTest.ok
                ? <span className="font-mono text-ink shrink-0">{providerTest.ip}</span>
                : <span className="text-brand-err truncate max-w-[45%]">{providerTest.error}</span>}
              <span className="text-muted font-mono shrink-0">{providerTest.ms}ms</span>
            </div>
          )}

          <div className="text-[10px] text-muted mt-2 leading-4">
            Each account becomes <code>LOGIN__sessid.rpt&lt;id&gt;</code> automatically
            (one sticky session per account). Country adds <code>__cr.xx;</code> before
            <code> sessid</code>. Password stays on the server and is never sent back to the browser.
          </div>
        </div>
      ) : (
        <div className="mt-4">
          <label className="block text-[11px] text-muted">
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
        </div>
      )}
    </section>
  )
}
