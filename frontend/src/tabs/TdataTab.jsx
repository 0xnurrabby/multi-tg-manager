import { useCallback, useEffect, useMemo, useState } from 'react'
import { Endpoints } from '../lib/api'
import { useToast } from '../lib/toast.jsx'
import { useBulkProgress } from '../lib/useBulkProgress'
import { ageLabel, ageTimestamp, fmtDate, sortByAge } from '../lib/util'
import AccountAvatar from '../components/AccountAvatar'
import ProgressModal from '../components/ProgressModal'

// 900 accounts in the DOM makes the tab crawl; render a window and rely on search.
const RENDER_LIMIT = 250

// Age must come from the oldest 777000 message only. created_at is just the
// order this tool first saw the account, so it must never drive a "1mo+" claim.
function ageDays(a) {
  if (!a?.tg_since) return null
  const t = ageTimestamp({ tg_since: a.tg_since })
  if (!Number.isFinite(t) || t >= Number.MAX_SAFE_INTEGER) return null
  return Math.max(0, Math.floor((Date.now() - t) / 86400000))
}

function fmtSize(bytes) {
  const n = Number(bytes || 0)
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${n} B`
}

function accountName(a) {
  return `${a.first_name || ''} ${a.last_name || ''}`.trim() || a.phone
}

export default function TdataTab({ accounts, onDone }) {
  const toast = useToast()
  const { progress, run, close } = useBulkProgress()

  // 'off' = accounts without 2FA (ready to export), 'on' = accounts with 2FA
  const [side, setSide] = useState('off')
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState('oldest')
  const [minAge, setMinAge] = useState('any')
  const [ids, setIds] = useState([])

  const [newPassword, setNewPassword] = useState('')
  const [newHint, setNewHint] = useState('')
  const [passwordBank, setPasswordBank] = useState('')

  const [sourceDir, setSourceDir] = useState('')
  const [scan, setScan] = useState(null)
  const [scanning, setScanning] = useState(false)
  const [includeSaved, setIncludeSaved] = useState(false)
  // AccsMarket's link-based supply takes one archive (one link) per account.
  const [perAccount, setPerAccount] = useState(true)
  const [exporting, setExporting] = useState(false)
  const [converting, setConverting] = useState(false)
  const [exportResult, setExportResult] = useState(null)
  const [publishing, setPublishing] = useState(false)
  const [publishResult, setPublishResult] = useState(null)
  const [syncing, setSyncing] = useState(false)

  const [archives, setArchives] = useState([])

  const onCount = useMemo(() => accounts.filter((a) => a.has_2fa).length, [accounts])
  const doneCount = useMemo(() => accounts.filter((a) => a.tdata_done_at).length, [accounts])
  // "2FA off" means ready to convert: no 2FA and not built yet.
  const offCount = useMemo(
    () => accounts.filter((a) => !a.has_2fa && !a.tdata_done_at && a.sell_source !== 'security').length,
    [accounts],
  )
  const aged30 = useMemo(() => accounts.filter((a) => (ageDays(a) || 0) >= 30).length, [accounts])

  const sideList = useMemo(() => {
    if (side === 'on') return accounts.filter((a) => a.has_2fa)
    if (side === 'done') return accounts.filter((a) => a.tdata_done_at)
    return accounts.filter(
      (a) => !a.has_2fa && !a.tdata_done_at && a.sell_source !== 'security',
    )
  }, [accounts, side])

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    let list = sideList

    if (q) {
      list = list.filter((a) => {
        const name = accountName(a).toLowerCase()
        return (
          name.includes(q) ||
          (a.phone || '').toLowerCase().includes(q) ||
          (a.username || '').toLowerCase().includes(q)
        )
      })
    }

    if (minAge !== 'any') {
      const need = minAge === '30d' ? 30 : minAge === '90d' ? 90 : minAge === '1y' ? 365 : 0
      list = list.filter((a) => (ageDays(a) || 0) >= need)
    }

    if (sort === 'oldest') return sortByAge(list)
    if (sort === 'newest') {
      return list.slice().sort((a, b) => ageTimestamp(b) - ageTimestamp(a))
    }
    return list.slice().sort((a, b) => accountName(a).localeCompare(accountName(b)))
  }, [sideList, query, minAge, sort])

  const shown = visible.slice(0, RENDER_LIMIT)
  const allVisibleSelected = visible.length > 0 && visible.every((a) => ids.includes(a.id))

  const refreshArchives = useCallback(() => {
    Endpoints.tdataExports()
      .then((r) => setArchives(r?.items || []))
      .catch(() => setArchives([]))
  }, [])

  useEffect(() => { refreshArchives() }, [refreshArchives])

  // Selection belongs to one side only; switching sides clears it so a 2FA-off
  // run never mixes with a 2FA-on export.
  function switchSide(next) {
    setSide(next)
    setIds([])
    setExportResult(null)
  }

  function toggle(id) {
    setIds((arr) => (arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]))
  }

  function toggleAll() {
    if (allVisibleSelected) {
      const visibleIds = new Set(visible.map((a) => a.id))
      setIds((arr) => arr.filter((id) => !visibleIds.has(id)))
    } else {
      setIds((arr) => [...new Set([...arr, ...visible.map((a) => a.id)])])
    }
  }

  function bankList() {
    return passwordBank.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
  }

  async function turnOff2fa() {
    if (!ids.length) return toast.error('Select accounts first')
    const liveIds = ids.filter((id) =>
      accounts.some((a) => a.id === id && a.status === 'connected'))
    if (!liveIds.length) return toast.error('Selected accounts are not connected')
    if (liveIds.length < ids.length) toast.info(`${ids.length - liveIds.length} not-connected skipped`)
    if (!confirm(`Turn OFF 2FA on ${liveIds.length} account(s)?\n\nThe saved password from login is tried first, then the password list.`)) return
    await run(`2FA off (${liveIds.length})`, (onEvent) =>
      Endpoints.bulk2faOff({ account_ids: liveIds, password_bank: bankList(), source: 'tdata' }, onEvent))
    setIds([])
    // the accounts just moved to the "2FA off" side
    setSide('off')
    onDone?.()
  }

  async function turnOn2fa() {
    if (!ids.length) return toast.error('Select accounts first')
    if (!newPassword.trim()) return toast.error('Write the new 2FA password')
    if (newPassword.trim().length < 6) return toast.error('Telegram needs at least 6 characters')
    const liveIds = ids.filter((id) =>
      accounts.some((a) => a.id === id && a.status === 'connected'))
    if (!liveIds.length) return toast.error('Selected accounts are not connected')
    if (!confirm(`Turn ON 2FA for ${liveIds.length} account(s)?\n\nThe same password is used for every selected account.`)) return
    await run(`2FA on (${liveIds.length})`, (onEvent) =>
      Endpoints.bulk2fa({
        account_ids: liveIds,
        new_password: newPassword.trim(),
        hint: newHint.trim(),
        password_bank: bankList(),
      }, onEvent))
    setIds([])
    setSide('on')
    onDone?.()
  }

  async function autoConvert() {
    if (!ids.length) return toast.error('Select accounts first')
    if (!confirm(
      `Convert ${ids.length} account session(s) to tdata?\n\n` +
      'Offline: no login code and no Telegram Desktop needed. ' +
      'The folders are written inside the app and filled into the path below.',
    )) return

    setConverting(true)
    let sourceFromServer = ''
    try {
      await run(`Convert to tdata (${ids.length})`, (onEvent) =>
        Endpoints.tdataConvert(ids, (evt) => {
          if (evt.type === 'done' && evt.source_dir) sourceFromServer = evt.source_dir
          onEvent(evt)
        }))
    } finally {
      setConverting(false)
    }

    if (!sourceFromServer) return
    setSourceDir(sourceFromServer)
    setScan(null)
    setExportResult(null)
    try {
      const result = await Endpoints.tdataScan(sourceFromServer)
      setScan(result)
      if (result.ready) toast.success(`${result.ready} tdata folder(s) ready - press Build zip`)
      else toast.error('Converted, but no folder matched an account')
    } catch (error) {
      toast.error(error.message)
    }
    onDone?.()
  }

  async function publishToCatbox() {
    if (!ids.length) return toast.error('Select accounts first')
    if (!sourceDir.trim()) return toast.error('Build or scan the tdata folder first')
    if (!confirm(
      `Upload ${ids.length} separate zip(s) to catbox.moe?\n\n` +
      'Each link is a live login: anyone who gets it can use that account. ' +
      'Keep the links private and delete the files after the sale.',
    )) return

    setPublishing(true)
    setPublishResult(null)
    let doneEvent = null
    try {
      await run(`Upload to catbox (${ids.length})`, (onEvent) =>
        Endpoints.tdataPublish(ids, sourceDir.trim(), (evt) => {
          if (evt.type === 'done') doneEvent = evt
          onEvent(evt)
        }))
    } finally {
      setPublishing(false)
    }

    if (doneEvent) {
      setPublishResult(doneEvent)
      if (doneEvent.success) toast.success(`${doneEvent.success} link(s) ready`)
      if (doneEvent.failed) toast.error(`${doneEvent.failed} upload(s) failed`)
    }
  }

  async function copyLinks() {
    const text = (publishResult?.items || []).map((row) => row.url).join('\n')
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      toast.success('All links copied')
    } catch {
      toast.error('Copy failed - select the text and copy manually')
    }
  }

  async function syncDone() {
    setSyncing(true)
    try {
      const result = await Endpoints.tdataDoneSync()
      toast.success(`${result.marked} account(s) marked done · ${result.matched} matched`)
      onDone?.()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setSyncing(false)
    }
  }

  async function moveBack() {
    if (!ids.length) return toast.error('Select accounts first')
    if (!confirm(`Move ${ids.length} account(s) back to the 2FA off list?`)) return
    try {
      await Endpoints.tdataDoneReset(ids)
      setIds([])
      onDone?.()
      toast.success('Moved back to 2FA off')
    } catch (error) {
      toast.error(error.message)
    }
  }

  async function clearConverted() {
    if (!confirm('Delete every converted tdata folder inside the app?')) return
    try {
      await Endpoints.tdataClearSource()
      setScan(null)
      setExportResult(null)
      toast.success('Converted folder cleared')
    } catch (error) {
      toast.error(error.message)
    }
  }

  async function scanFolder() {
    if (!sourceDir.trim()) return toast.error('Paste the folder that holds your tdata folders')
    setScanning(true)
    setScan(null)
    try {
      const result = await Endpoints.tdataScan(sourceDir.trim())
      setScan(result)
      if (!result.ready) toast.error('No ready folder found - check the path and folder names')
      else toast.success(`${result.ready} folder(s) matched an account`)
    } catch (error) {
      toast.error(error.message)
    } finally {
      setScanning(false)
    }
  }

  async function buildZip() {
    if (!ids.length) return toast.error('Select accounts first')
    if (!sourceDir.trim()) return toast.error('Add the tdata source folder')
    setExporting(true)
    setExportResult(null)
    try {
      const result = await Endpoints.tdataExport({
        account_ids: ids,
        source_dir: sourceDir.trim(),
        include_saved_password: includeSaved,
        per_account: perAccount,
      })
      setExportResult(result)
      if (result.ok) {
        toast.success(`Zip ready: ${result.filename}`)
        refreshArchives()
        onDone?.()
      } else {
        toast.error(result.error || 'Nothing was exported')
      }
    } catch (error) {
      toast.error(error.message)
    } finally {
      setExporting(false)
    }
  }

  async function removeArchive(name) {
    if (!confirm(`Delete ${name}?`)) return
    try {
      await Endpoints.tdataDeleteExport(name)
      refreshArchives()
      toast.success('Archive deleted')
    } catch (error) {
      toast.error(error.message)
    }
  }

  return (
    <div className="space-y-4">
      {/* header */}
      <section className="nb-card p-5">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div>
            <div className="micro-label">Tdata workspace</div>
            <h1 className="display-title text-[28px] mt-1">Sell-ready account bundles</h1>
            <p className="text-sm text-muted mt-2 max-w-[70ch] leading-6">
              The tdata selling flow. Accounts turned off here stay out of <b>For Sell</b>, and
              For Sell only shows accounts whose 2FA you turned off in <b>Security</b>. Convert,
              then build the AccsMarket zip; built accounts move to the <b>Done</b> list.
            </p>
          </div>
          <div className="flex gap-2 flex-wrap">
            <span className="nb-badge bg-brand-ok text-black">{accounts.length} accounts</span>
            <span className="nb-badge bg-brand-warn text-black">{aged30} are 1mo+</span>
          </div>
        </div>

        <div className="nb-note nb-note-info px-3 py-2 mt-4 text-[11px] leading-5">
          <b>Fast path:</b> select accounts and press <b>Auto-convert</b> - tdata is rebuilt offline
          from the saved session key (no login code, no Telegram Desktop). <b>Manual path:</b> open
          Telegram Desktop for an account, close it, copy its <code>tdata</code> folder into a
          phone-named folder and point this tab at it. Either way the folders are validated before
          anything is zipped.
        </div>
      </section>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        {/* accounts */}
        <section className="nb-card p-5 xl:col-span-2">
          <div className="grid grid-cols-3 gap-1">
            <button
              type="button"
              className={'nb-tab ' + (side === 'off' ? 'nb-tab-active' : '')}
              onClick={() => switchSide('off')}
            >
              2FA off · {offCount}
            </button>
            <button
              type="button"
              className={'nb-tab ' + (side === 'on' ? 'nb-tab-active' : '')}
              onClick={() => switchSide('on')}
            >
              2FA on · {onCount}
            </button>
            <button
              type="button"
              className={'nb-tab ' + (side === 'done' ? 'nb-tab-active' : '')}
              onClick={() => switchSide('done')}
            >
              Done · {doneCount}
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 mt-3">
            <input
              className="nb-input sm:col-span-3"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search name, phone or @username…"
            />
            <select className="nb-input" value={minAge} onChange={(e) => setMinAge(e.target.value)}>
              <option value="any">Any age</option>
              <option value="30d">1 month+</option>
              <option value="90d">3 months+</option>
              <option value="1y">1 year+</option>
            </select>
            <select className="nb-input" value={sort} onChange={(e) => setSort(e.target.value)}>
              <option value="oldest">Oldest first</option>
              <option value="newest">Newest first</option>
              <option value="name">Name A-Z</option>
            </select>
            <button type="button" className="nb-btn" onClick={toggleAll} disabled={!visible.length}>
              {allVisibleSelected ? 'Clear visible' : `Select visible (${visible.length})`}
            </button>
          </div>

          <div className="flex items-center gap-2 mt-2 text-[11px] text-muted flex-wrap">
            <span>{visible.length} account(s) in this tab</span>
            {ids.length > 0 && <span className="nb-badge bg-ink text-paper">{ids.length} selected</span>}
            {visible.length > RENDER_LIMIT && (
              <span>showing first {RENDER_LIMIT} - use search to narrow</span>
            )}
            {ids.length > 0 && (
              <button className="nb-btn !py-0.5 !px-2 text-[10px] ml-auto" onClick={() => setIds([])}>
                Clear selection
              </button>
            )}
          </div>

          <div className="mt-3 max-h-[62vh] overflow-y-auto pr-1 space-y-1">
            {shown.map((a) => {
              const days = ageDays(a)
              return (
                <label
                  key={a.id}
                  className={
                    'nb-card-sm px-2.5 py-2 flex items-center gap-2.5 cursor-pointer ' +
                    (ids.includes(a.id) ? 'ring-1 ring-[color:var(--ink)]' : '')
                  }
                >
                  <input type="checkbox" checked={ids.includes(a.id)} onChange={() => toggle(a.id)} />
                  <AccountAvatar account={a} size={32} showOnline />
                  <div className="min-w-0 flex-1">
                    <div className="text-[13px] font-medium truncate">{accountName(a)}</div>
                    <div className="text-[10px] font-mono text-muted truncate">
                      {a.phone}{a.username ? ` · @${a.username}` : ''}
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="text-[11px] font-mono">{ageLabel(a.tg_since) || 'unknown'}</div>
                    {side === 'done' && a.tdata_done_at ? (
                      <div className="text-[9px] text-muted">done {fmtDate(a.tdata_done_at)}</div>
                    ) : days !== null && days >= 30 ? (
                      <span className="nb-badge bg-brand-ok text-black !text-[9px]">1mo+</span>
                    ) : null}
                  </div>
                  <span
                    className={
                      'w-2 h-2 rounded-full shrink-0 ' +
                      (a.status === 'connected' ? 'bg-brand-ok' : 'bg-brand-warn')
                    }
                    title={a.status}
                  />
                </label>
              )
            })}
            {!shown.length && (
              <div className="text-sm text-muted py-8 text-center">
                Nothing here.{' '}
                {side === 'on'
                  ? 'No account has 2FA on.'
                  : side === 'done'
                    ? 'No tdata built yet — convert an account first.'
                    : 'Every 2FA-off account already has its tdata.'}
              </div>
            )}
          </div>
        </section>

        {/* actions */}
        <div className="space-y-4">
          {side !== 'done' && (
          <section className="nb-card p-5">
            <div className="micro-label">{side === 'on' ? '2FA on · turn it off' : '2FA off · turn it on'}</div>
            <h2 className="display-title text-[20px] mt-1">
              {side === 'on' ? 'Turn off 2FA' : 'Turn on 2FA'}
            </h2>

            {side === 'on' ? (
              <>
                <p className="text-[11px] text-muted mt-2 leading-5">
                  AccsMarket needs accounts without 2FA. The password saved at login is tried
                  first; add extras below only for accounts the app does not remember.
                </p>
                <button className="nb-btn-pri mt-3 w-full" onClick={turnOff2fa} disabled={!ids.length}>
                  Turn off 2FA · {ids.length}
                </button>
              </>
            ) : (
              <>
                <p className="text-[11px] text-muted mt-2 leading-5">
                  Only needed if you want to protect an account again. Export does not require it.
                </p>
                <label className="block text-[10px] text-muted mt-3">
                  New 2FA password
                  <input
                    type="password"
                    className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="same for every selected account"
                  />
                </label>
                <label className="block text-[10px] text-muted mt-2">
                  Hint (optional)
                  <input
                    className="nb-input !py-1 text-[11px] mt-0.5"
                    value={newHint}
                    onChange={(e) => setNewHint(e.target.value)}
                  />
                </label>
                <button className="nb-btn-pri mt-3 w-full" onClick={turnOn2fa} disabled={!ids.length}>
                  Turn on 2FA · {ids.length}
                </button>
              </>
            )}

            <label className="block text-[10px] text-muted mt-3">
              Extra current passwords (one per line, max 5 tried)
              <textarea
                className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                rows={3}
                value={passwordBank}
                onChange={(e) => setPasswordBank(e.target.value)}
                placeholder="only for accounts whose saved password is missing"
              />
            </label>
          </section>
          )}

          {side === 'done' && (
            <section className="nb-card p-5">
              <div className="micro-label">Tdata done</div>
              <h2 className="display-title text-[20px] mt-1">Already converted</h2>
              <p className="text-[11px] text-muted mt-2 leading-5">
                These accounts already have a tdata folder, so they no longer appear in the
                2FA off list. Select a few and press <b>Auto-convert</b> to rebuild them, or
                <b> Build zip</b> to export them again.
              </p>
              <button className="nb-btn w-full mt-3" onClick={syncDone} disabled={syncing}>
                {syncing ? 'Checking…' : 'Sync done from built zips'}
              </button>
              <div className="text-[10px] text-muted mt-1 leading-4">
                Marks accounts whose tdata already exists in a built zip or the converted folder.
              </div>
              <button className="nb-btn w-full mt-2" onClick={moveBack} disabled={!ids.length}>
                Move back to 2FA OFF · {ids.length}
              </button>
            </section>
          )}

          <section className="nb-card p-5">
            <div className="micro-label">Build zip</div>
            <h2 className="display-title text-[20px] mt-1">AccsMarket bundle</h2>

            <button
              className="nb-btn-pri mt-3 w-full"
              onClick={autoConvert}
              disabled={!ids.length || converting}
            >
              {converting ? 'Converting…' : `⚡ Auto-convert ${ids.length} → tdata`}
            </button>
            <div className="text-[10px] text-muted mt-1 leading-4">
              Offline conversion from the saved session key. No login code, no Telegram Desktop.
              Output goes into the app and fills the folder below automatically.
            </div>
            <div className="text-[10px] text-brand-warn mt-1 leading-4">
              The folder keeps this app's own session key, so remove the account from the manager
              once it is sold - otherwise you and the buyer share one login.
            </div>

            <div className="micro-label mt-4 mb-1">or use a folder you exported yourself</div>

            <label className="block text-[10px] text-muted mt-1">
              Folder with your tdata exports
              <input
                className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
                value={sourceDir}
                onChange={(e) => setSourceDir(e.target.value)}
                placeholder="C:\Users\you\desktop-tdata"
              />
            </label>
            <div className="flex gap-2 mt-2">
              <button className="nb-btn !py-1.5 !px-3 text-xs flex-1" onClick={scanFolder} disabled={scanning}>
                {scanning ? 'Scanning…' : 'Scan folder'}
              </button>
              <button className="nb-btn !py-1.5 !px-3 text-xs" onClick={clearConverted} disabled={converting}>
                Clear converted
              </button>
            </div>

            {scan && (
              <div className="mt-3 text-[11px] space-y-1">
                <div className="flex gap-2 flex-wrap">
                  <span className="nb-badge bg-brand-ok text-black">{scan.ready} ready</span>
                  <span className="nb-badge bg-brand-warn text-black">{scan.no_account} no account</span>
                  <span className="nb-badge bg-brand-err text-black">{scan.not_tdata} not tdata</span>
                </div>
                <div className="max-h-32 overflow-auto font-mono text-[10px] text-muted">
                  {scan.folders.slice(0, 60).map((row, i) => (
                    <div key={i} className="truncate">
                      <span className={
                        row.status === 'ready' ? 'text-brand-ok' : 'text-brand-err'
                      }>●</span>{' '}
                      {row.phone || '?'} · {row.status}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {side === 'on' && (
              <div className="nb-note nb-note-warn px-2.5 py-1.5 text-[10px] mt-2 leading-4">
                These accounts still have 2FA on, so the export would block every one of them.
                Turn 2FA off first, then switch to the <b>2FA off</b> tab.
              </div>
            )}

            <label className="flex items-start gap-2 mt-3 text-[11px]">
              <input
                type="checkbox"
                checked={perAccount}
                onChange={(e) => setPerAccount(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                <b>One zip per account</b> — AccsMarket wants one link per line, so every
                archive must hold a single account. This bundle contains
                <code> &lt;phone&gt;.zip</code> files.
              </span>
            </label>

            <label className="flex items-start gap-2 mt-2 text-[11px]">
              <input
                type="checkbox"
                checked={includeSaved}
                onChange={(e) => setIncludeSaved(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                Write the saved 2FA password into <code>accounts.txt</code>.
                Off = every line ends with <code>-</code> (2FA already removed).
              </span>
            </label>

            <button
              className="nb-btn-pri mt-3 w-full"
              onClick={buildZip}
              disabled={exporting || !ids.length || side === 'on'}
            >
              {exporting ? 'Building…' : `Build zip · ${ids.length} account(s)`}
            </button>

            {exportResult && (
              <div className="mt-3">
                {exportResult.ok ? (
                  <div className="nb-note nb-note-info px-3 py-2 text-[11px]">
                    <div className="font-medium">{exportResult.filename}</div>
                    <div className="text-muted">
                      {exportResult.included.length} account(s) · {fmtSize(exportResult.size)} ·{' '}
                      {exportResult.per_account
                        ? `${exportResult.lines} separate .zip inside`
                        : `${exportResult.lines} data line(s)`}
                    </div>
                    <a
                      className="nb-btn !py-1 !px-2 text-[11px] mt-2 inline-flex"
                      href={Endpoints.tdataDownloadUrl(exportResult.filename)}
                    >
                      Download zip
                    </a>
                  </div>
                ) : (
                  <div className="nb-note nb-note-err px-3 py-2 text-[11px]">{exportResult.error}</div>
                )}
                {!!exportResult.blocked?.length && (
                  <div className="text-[10px] text-brand-err mt-2">
                    {exportResult.blocked.length} blocked (2FA still on):{' '}
                    {exportResult.blocked.slice(0, 4).map((r) => r.phone).join(', ')}
                    {exportResult.blocked.length > 4 ? '…' : ''}
                  </div>
                )}
                {!!exportResult.missing?.length && (
                  <div className="text-[10px] text-brand-warn mt-1">
                    {exportResult.missing.length} missing tdata folder:{' '}
                    {exportResult.missing.slice(0, 4).map((r) => r.phone).join(', ')}
                    {exportResult.missing.length > 4 ? '…' : ''}
                  </div>
                )}
              </div>
            )}

            <div className="text-[10px] text-muted mt-3 leading-4">
              Rules applied: folder name must be the phone number, <code>key_datas</code> must
              exist inside, 2FA must be off, and <code>accounts.txt</code> uses
              <code> phone:password</code> with a colon.
            </div>
          </section>

          <section className="nb-card p-5">
            <div className="micro-label">Publish</div>
            <h2 className="display-title text-[20px] mt-1">Upload to catbox.moe</h2>
            <p className="text-[11px] text-muted mt-2 leading-5">
              Builds one zip per selected account and uploads each one. You get a text file with
              one direct link per line, ready to paste into the AccsMarket supply box.
            </p>
            <button
              className="nb-btn-pri mt-3 w-full"
              onClick={publishToCatbox}
              disabled={!ids.length || publishing || side === 'on'}
            >
              {publishing ? 'Uploading…' : `☁ Upload ${ids.length} account(s)`}
            </button>
            {side === 'on' && (
              <div className="text-[10px] text-brand-warn mt-1">Switch to the 2FA off tab first.</div>
            )}

            {publishResult && (
              <div className="mt-3">
                <div className="flex gap-2 flex-wrap text-[11px]">
                  <span className="nb-badge bg-brand-ok text-black">{publishResult.success} uploaded</span>
                  {!!publishResult.failed && (
                    <span className="nb-badge bg-brand-err text-black">{publishResult.failed} failed</span>
                  )}
                </div>

                {!!publishResult.items?.length && (
                  <>
                    <textarea
                      readOnly
                      className="nb-input font-mono text-[10px] mt-2"
                      rows={5}
                      value={publishResult.items.map((row) => row.url).join('\n')}
                      onFocus={(e) => e.target.select()}
                    />
                    <div className="flex gap-2 mt-2 flex-wrap">
                      <button className="nb-btn !py-1 !px-2 text-[11px]" onClick={copyLinks}>
                        Copy all links
                      </button>
                      {publishResult.supply && (
                        <a
                          className="nb-btn !py-1 !px-2 text-[11px]"
                          href={Endpoints.tdataSupplyUrl(publishResult.supply)}
                        >
                          Download supply.txt
                        </a>
                      )}
                    </div>
                  </>
                )}

                {!!publishResult.blocked?.length && (
                  <div className="text-[10px] text-brand-err mt-1">
                    {publishResult.blocked.length} blocked (2FA on)
                  </div>
                )}
                {!!publishResult.missing?.length && (
                  <div className="text-[10px] text-brand-warn mt-1">
                    {publishResult.missing.length} missing tdata folder
                  </div>
                )}
              </div>
            )}
          </section>

          <section className="nb-card p-5">
            <div className="flex items-center justify-between">
              <div>
                <div className="micro-label">Saved archives</div>
                <h2 className="display-title text-[18px] mt-1">Built zips</h2>
              </div>
              <button className="nb-btn !py-1 !px-2 text-[10px]" onClick={refreshArchives}>Refresh</button>
            </div>
            <div className="mt-2 space-y-1 max-h-56 overflow-auto">
              {archives.map((row) => (
                <div key={row.name} className="nb-card-sm px-2 py-1.5 text-[11px] flex items-center gap-2">
                  <span className="font-mono truncate flex-1">{row.name}</span>
                  <span className="text-muted shrink-0">{fmtSize(row.size)}</span>
                  <a className="nb-btn !py-0.5 !px-1.5 text-[10px]" href={Endpoints.tdataDownloadUrl(row.name)}>
                    Get
                  </a>
                  <button className="nb-btn-err !py-0.5 !px-1.5 text-[10px]" onClick={() => removeArchive(row.name)}>
                    Del
                  </button>
                </div>
              ))}
              {!archives.length && <div className="text-[11px] text-muted py-3">No zip built yet.</div>}
            </div>
          </section>
        </div>
      </div>

      <ProgressModal progress={progress} onClose={close} />
    </div>
  )
}
