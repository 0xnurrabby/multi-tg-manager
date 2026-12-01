import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Endpoints } from '../lib/api'
import { useToast } from '../lib/toast.jsx'
import {
  filterReportAccounts,
  proxyCapacity,
  REPORT_REASONS,
  splitProxyLines,
} from '../lib/report'
import ReportAccountPicker from '../components/report/ReportAccountPicker.jsx'
import ReportTargetCard from '../components/report/ReportTargetCard.jsx'
import ReportProxyCard from '../components/report/ReportProxyCard.jsx'
import ReportMonitor from '../components/report/ReportMonitor.jsx'
import ReportHistory from '../components/report/ReportHistory.jsx'

const RUN_KEY = 'tg_report_run'

export default function ReportTab({ accounts = [] }) {
  const toast = useToast()

  const [filters, setFilters] = useState({
    search: '',
    minAgeDays: 365,
    twofa: 'any',
    count: 20,
  })
  const [target, setTarget] = useState('')
  const [reason, setReason] = useState('scam')
  const [messages, setMessages] = useState('')
  const [note, setNote] = useState('')
  const [proxies, setProxies] = useState('')
  const [stickyTemplate, setStickyTemplate] = useState('')
  const [useProvider, setUseProvider] = useState(false)
  const [provider, setProvider] = useState(null)
  const [providerForm, setProviderForm] = useState({
    host: 'gw.dataimpulse.com',
    port: 823,
    protocol: 'http',
    login: '',
    password: '',
    country: '',
  })
  const [providerSaving, setProviderSaving] = useState(false)
  const [providerTesting, setProviderTesting] = useState(false)
  const [providerTest, setProviderTest] = useState(null)
  const [delayMin, setDelayMin] = useState(15)
  const [delayMax, setDelayMax] = useState(45)
  const [concurrency, setConcurrency] = useState(2)
  const [skipReported, setSkipReported] = useState(true)
  const [dryRun, setDryRun] = useState(false)

  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [tests, setTests] = useState([])
  const [testing, setTesting] = useState(false)
  const [run, setRun] = useState(null)
  const [busy, setBusy] = useState(false)
  const [history, setHistory] = useState([])
  const [cooldowns, setCooldowns] = useState([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [clearingId, setClearingId] = useState(null)
  const didInit = useRef(false)

  const eligible = useMemo(() => filterReportAccounts(accounts, filters), [accounts, filters])
  const proxyLines = useMemo(() => splitProxyLines(proxies), [proxies])
  const capacity = useMemo(() => proxyCapacity(proxyLines, stickyTemplate), [proxyLines, stickyTemplate])
  const effectiveCapacity = useProvider ? Infinity : capacity
  const runIsActive = run?.status === 'running' || run?.status === 'paused'
  const providerReady = !!(provider?.login && provider?.has_password)
  const selectedCount = selectedIds.size

  // First load: preselect the oldest N eligible accounts.
  useEffect(() => {
    if (didInit.current || eligible.length === 0) return
    didInit.current = true
    setSelectedIds(new Set(eligible.slice(0, filters.count).map((account) => account.id)))
  }, [eligible, filters.count])

  // Drop selections that no longer pass the current filters.
  useEffect(() => {
    setSelectedIds((previous) => {
      const allowed = new Set(eligible.map((account) => account.id))
      let changed = false
      const next = new Set()
      for (const id of previous) {
        if (allowed.has(id)) next.add(id)
        else changed = true
      }
      return changed ? next : previous
    })
  }, [eligible])

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true)
    try {
      const [campaigns, cooling] = await Promise.all([
        Endpoints.reportHistory().catch(() => []),
        Endpoints.reportCooldowns().catch(() => []),
      ])
      setHistory(campaigns || [])
      setCooldowns(cooling || [])
    } finally {
      setHistoryLoading(false)
    }
  }, [])

  // Resume the last run from localStorage after a reload / tab switch.
  useEffect(() => {
    loadHistory()
    Endpoints.reportProvider()
      .then((config) => {
        setProvider(config)
        setProviderForm((form) => ({
          ...form,
          host: config.host || form.host,
          port: config.port || form.port,
          protocol: config.protocol || form.protocol,
          login: config.login || '',
          country: config.country || '',
          password: '',
        }))
        if (config.login && config.has_password) setUseProvider(true)
      })
      .catch(() => { /* provider is optional */ })

    let saved = null
    try { saved = localStorage.getItem(RUN_KEY) } catch { /* ignore */ }
    if (!saved) return
    Endpoints.reportRun(saved)
      .then((snapshot) => setRun(snapshot))
      .catch(() => {
        try { localStorage.removeItem(RUN_KEY) } catch { /* ignore */ }
      })
  }, [loadHistory])

  // Poll a live campaign. A finished snapshot stops the timer.
  useEffect(() => {
    if (!run?.run_id || !runIsActive) return
    let cancelled = false
    const tick = async () => {
      try {
        const next = await Endpoints.reportRun(run.run_id)
        if (cancelled) return
        setRun(next)
        if (next.status !== 'running' && next.status !== 'paused') loadHistory()
      } catch { /* transient poll failure */ }
    }
    const timer = setInterval(tick, 900)
    return () => { cancelled = true; clearInterval(timer) }
  }, [run?.run_id, runIsActive, loadHistory])

  function updateFilters(next) {
    setFilters(next)
  }

  function toggleAccount(id) {
    setSelectedIds((previous) => {
      const next = new Set(previous)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function selectOldest(count) {
    setSelectedIds(new Set(eligible.slice(0, Math.max(1, count)).map((account) => account.id)))
  }

  function selectAll() {
    setSelectedIds(new Set(eligible.map((account) => account.id)))
  }

  function clearSelection() {
    setSelectedIds(new Set())
  }

  async function testProxies() {
    if (!proxyLines.length && !stickyTemplate.trim()) {
      toast.error('Paste at least one proxy or a sticky template')
      return
    }
    setTesting(true)
    try {
      const result = await Endpoints.reportTestProxies({
        proxies: proxyLines.slice(0, 20),
        template: stickyTemplate.trim(),
      })
      const rows = result?.results || []
      setTests(rows)
      const online = rows.filter((row) => row.ok).length
      if (rows.length === 0) toast.info('No proxy lines to test')
      else if (online === 0) toast.error('No proxy responded')
      else toast.success(`${online}/${rows.length} proxy(s) online`)
    } catch (error) {
      toast.error(error.message)
    } finally {
      setTesting(false)
    }
  }

  async function saveProvider() {
    if (!providerForm.login.trim()) return toast.error('DataImpulse login is required')
    if (!providerForm.password && !provider?.has_password) {
      return toast.error('DataImpulse password is required')
    }
    setProviderSaving(true)
    try {
      const config = await Endpoints.reportSaveProvider({
        ...providerForm,
        login: providerForm.login.trim(),
        host: providerForm.host.trim() || 'gw.dataimpulse.com',
        country: providerForm.country.trim(),
        password: providerForm.password || null,
      })
      setProvider(config)
      setProviderForm((form) => ({
        ...form,
        host: config.host,
        port: config.port,
        protocol: config.protocol,
        login: config.login,
        country: config.country,
        password: '',
      }))
      setUseProvider(true)
      toast.success('DataImpulse gateway saved')
    } catch (error) {
      toast.error(error.message)
    } finally {
      setProviderSaving(false)
    }
  }

  async function testProviderGateway() {
    setProviderTesting(true)
    try {
      const result = await Endpoints.reportTestProvider()
      setProviderTest(result)
      if (result?.ok) toast.success(`Gateway online · ${result.ip}`)
      else toast.error(result?.error || 'Gateway test failed')
    } catch (error) {
      setProviderTest({ ok: false, line: '', ip: '', ms: 0, error: error.message })
      toast.error(error.message)
    } finally {
      setProviderTesting(false)
    }
  }

  async function startReport() {
    if (runIsActive) {
      toast.error('A campaign is already running - pause or stop it first')
      return
    }
    if (!target.trim()) return toast.error('Add a target')
    if (!messages.trim()) return toast.error('Add at least one report message')
    if (!selectedCount) return toast.error('Select at least one account')
    if (useProvider) {
      if (!providerReady) {
        return toast.error('Save the DataImpulse login/password first')
      }
    } else if (!proxyLines.length && !stickyTemplate.trim()) {
      return toast.error('Add a proxy pool or a sticky session template')
    }
    if (Number.isFinite(effectiveCapacity) && selectedCount > effectiveCapacity) {
      return toast.error(`Need ${selectedCount} unique proxies; only ${effectiveCapacity} found`)
    }
    const minDelay = Math.max(0, Number(delayMin) || 0)
    const maxDelay = Math.max(0, Number(delayMax) || 0)
    if (maxDelay < minDelay) return toast.error('Maximum delay must be at least the minimum')

    setBusy(true)
    try {
      const snapshot = await Endpoints.reportStart({
        target: target.trim(),
        reason,
        messages,
        note: note.trim(),
        account_ids: [...selectedIds],
        proxies: useProvider ? [] : proxyLines,
        sticky_template: useProvider ? '' : stickyTemplate.trim(),
        use_provider: useProvider,
        delay_min: minDelay,
        delay_max: maxDelay,
        concurrency: Number(concurrency) || 1,
        skip_reported: skipReported,
        dry_run: dryRun,
      })
      setRun(snapshot)
      try { localStorage.setItem(RUN_KEY, snapshot.run_id) } catch { /* ignore */ }
      toast.success(`Campaign started · ${snapshot.total} account(s)`)
      loadHistory()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setBusy(false)
    }
  }

  async function control(action, successMessage) {
    if (!run?.run_id) return
    setBusy(true)
    try {
      const snapshot = await action(run.run_id)
      setRun(snapshot)
      if (successMessage) toast.success(successMessage)
      if (snapshot.status !== 'running' && snapshot.status !== 'paused') loadHistory()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setBusy(false)
    }
  }

  function stopRun() {
    if (!run?.run_id) return
    if (!confirm('Emergency stop this campaign? The queue is cancelled immediately.')) return
    control(Endpoints.reportStop, 'Campaign stopped')
  }

  async function clearCooldown(accountId) {
    setClearingId(accountId)
    try {
      await Endpoints.reportClearCooldown(accountId)
      toast.success('Cooldown cleared')
      loadHistory()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setClearingId(null)
    }
  }

  const missingProxies = Number.isFinite(effectiveCapacity)
    ? Math.max(0, selectedCount - effectiveCapacity)
    : 0
  const reasonLabel = REPORT_REASONS.find((item) => item.value === reason)?.label || reason

  return (
    <div className="space-y-4">
      <section className="nb-card p-5">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="min-w-0">
            <div className="micro-label">Report</div>
            <h1 className="display-title text-[28px] mt-1">Report a scammer at scale</h1>
            <p className="text-sm text-muted mt-2 max-w-[72ch] leading-6">
              Each account warms up by resolving the target and reading a couple of messages,
              then sends one report through its <b>own dedicated proxy</b>. FloodWait pauses that
              account for 24h; three failures in a row pause the whole queue.
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className="nb-badge bg-white text-ink">
              {accounts.filter((account) => account.status === 'connected').length} connected
            </span>
            <span className="nb-badge bg-brand-pri text-black">{eligible.length} eligible</span>
            <span className={runIsActive ? 'nb-badge bg-brand-info text-black' : 'nb-badge bg-white text-ink'}>
              {runIsActive ? `running · ${run.completed}/${run.total}` : 'idle'}
            </span>
          </div>
        </div>
      </section>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <ReportAccountPicker
          accounts={accounts}
          filters={filters}
          onFilters={updateFilters}
          eligible={eligible}
          selectedIds={selectedIds}
          onToggle={toggleAccount}
          onSelectOldest={selectOldest}
          onSelectAll={selectAll}
          onClear={clearSelection}
          capacity={effectiveCapacity}
          proxyMode={useProvider ? (providerReady ? 'provider' : 'provider-missing') : (stickyTemplate.trim() ? 'template' : 'manual')}
          disabled={busy || runIsActive}
        />

        <div className="space-y-4">
          <ReportTargetCard
            target={target}
            onTarget={setTarget}
            reason={reason}
            onReason={setReason}
            messages={messages}
            onMessages={setMessages}
            note={note}
            onNote={setNote}
            disabled={busy || runIsActive}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <ReportProxyCard
          proxies={proxies}
          onProxies={setProxies}
          template={stickyTemplate}
          onTemplate={setStickyTemplate}
          capacity={effectiveCapacity}
          selectedCount={selectedCount}
          tests={tests}
          testing={testing}
          onTest={testProxies}
          useProvider={useProvider}
          onUseProvider={setUseProvider}
          provider={provider}
          providerForm={providerForm}
          onProviderForm={setProviderForm}
          onSaveProvider={saveProvider}
          onTestProvider={testProviderGateway}
          providerSaving={providerSaving}
          providerTesting={providerTesting}
          providerTest={providerTest}
          disabled={busy || runIsActive}
        />

        <section className="nb-card p-5">
          <div className="flex items-start justify-between gap-3 flex-wrap">
            <div>
              <div className="micro-label">05 · Safety & execution</div>
              <h2 className="display-title text-[22px] mt-1">Pace it like a human</h2>
            </div>
            <span className="nb-badge bg-white text-ink">{reasonLabel}</span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4">
            <div>
              <div className="text-[11px] text-muted mb-1">Random delay (jitter)</div>
              <div className="flex items-center gap-2">
                <input
                  type="number"
                  min="0"
                  max="600"
                  className="nb-input !py-1.5 text-sm"
                  value={delayMin}
                  onChange={(e) => setDelayMin(Number(e.target.value))}
                  disabled={busy || runIsActive}
                  aria-label="Minimum delay seconds"
                />
                <span className="text-[11px] text-muted">to</span>
                <input
                  type="number"
                  min="0"
                  max="600"
                  className="nb-input !py-1.5 text-sm"
                  value={delayMax}
                  onChange={(e) => setDelayMax(Number(e.target.value))}
                  disabled={busy || runIsActive}
                  aria-label="Maximum delay seconds"
                />
                <span className="text-[11px] text-muted shrink-0">sec</span>
              </div>
              <div className="text-[10px] text-muted mt-1">Between accounts, per worker. Default 15–45s.</div>
            </div>

            <div>
              <div className="text-[11px] text-muted mb-1">Max concurrency</div>
              <div className="flex gap-1">
                {[1, 2, 3].map((value) => (
                  <button
                    key={value}
                    type="button"
                    className={'nb-tab flex-1 ' + (concurrency === value ? 'nb-tab-active' : '')}
                    onClick={() => setConcurrency(value)}
                    disabled={busy || runIsActive}
                  >
                    {value}
                  </button>
                ))}
              </div>
              <div className="text-[10px] text-muted mt-1">Capped at 3 to avoid rate limits.</div>
            </div>

            <div>
              <div className="text-[11px] text-muted mb-1">Duplicate guard</div>
              <label className="flex items-center gap-2 text-[12px] cursor-pointer">
                <input
                  type="checkbox"
                  checked={skipReported}
                  onChange={(e) => setSkipReported(e.target.checked)}
                  disabled={busy || runIsActive}
                />
                Skip accounts that already reported this target
              </label>
              <div className="text-[10px] text-muted mt-1">
                Checked against every successful campaign in history.
              </div>
            </div>

            <div>
              <div className="text-[11px] text-muted mb-1">Dry run</div>
              <label className="flex items-center gap-2 text-[12px] cursor-pointer">
                <input
                  type="checkbox"
                  checked={dryRun}
                  onChange={(e) => setDryRun(e.target.checked)}
                  disabled={busy || runIsActive}
                />
                Warm-up only (send no report)
              </label>
              <div className="text-[10px] text-muted mt-1">
                Resolves the target and reads messages through the proxy — perfect for a safe test.
              </div>
            </div>
          </div>

          <div className="flex items-center gap-3 mt-5 flex-wrap">
            <button
              className="nb-btn-pri !py-2 !px-5 text-sm"
              onClick={startReport}
              disabled={busy || runIsActive}
            >
              {busy ? 'Starting…' : `${dryRun ? 'Start dry run' : 'Start report'} · ${selectedCount} account(s)`}
            </button>
            {runIsActive && (
              <span className="text-[11px] text-muted">
                A campaign is running. Use the monitor below to pause or stop it.
              </span>
            )}
            {!runIsActive && missingProxies > 0 && (
              <span className="text-[11px] text-brand-err">
                {missingProxies} more unique proxy line(s) needed.
              </span>
            )}
            {!runIsActive && !missingProxies && useProvider && providerReady && (
              <span className="text-[11px] text-muted">
                DataImpulse gateway · one sticky session per account.
              </span>
            )}
            {!runIsActive && useProvider && !providerReady && (
              <span className="text-[11px] text-brand-err">
                Save the DataImpulse gateway login/password first.
              </span>
            )}
            {!runIsActive && !missingProxies && !useProvider && proxyLines.length > 0 && (
              <span className="text-[11px] text-muted">
                {proxyLines.length} proxy line(s) ready · 1-to-1 binding enforced.
              </span>
            )}
          </div>
        </section>
      </div>

      <ReportMonitor
        run={run}
        busy={busy}
        onPause={() => control(Endpoints.reportPause, 'Campaign paused')}
        onResume={() => control(Endpoints.reportResume, 'Campaign resumed')}
        onStop={stopRun}
      />

      <ReportHistory
        history={history}
        cooldowns={cooldowns}
        loading={historyLoading}
        onRefresh={loadHistory}
        onClearCooldown={clearCooldown}
        clearingId={clearingId}
      />
    </div>
  )
}
