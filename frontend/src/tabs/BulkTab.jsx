import { useEffect, useState, useRef, useMemo } from 'react'
import { Endpoints } from '../lib/api'
import { useToast } from '../lib/toast.jsx'
import ProgressModal from '../components/ProgressModal.jsx'
import { useBulkProgress } from '../lib/useBulkProgress'

// Parse CSV/TXT: each line = "firstname,lastname,username,bio".
// username is col 3 (no separators inside it); bio is col 4+ (commas inside bio
// allowed by taking the rest). Any field may be blank to skip it.
function parseCsv(text) {
  const rows = []
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) continue
    // allow tab or comma separator
    const sep = line.includes('\t') ? '\t' : ','
    const parts = line.split(sep)
    const first = (parts[0] ?? '').trim()
    const last = (parts[1] ?? '').trim()
    const username = (parts[2] ?? '').trim().replace(/^@/, '')
    const bio = parts.slice(3).join(sep).trim()
    rows.push({ first_name: first, last_name: last, username, bio })
  }
  return rows
}

export default function BulkTab({ accounts, onDone }) {
  const toast = useToast()
  const { progress, run, close } = useBulkProgress()
  const [ids, setIds] = useState([])
  // simple mode (one value to all)
  const [firstName, setFirstName] = useState('')
  const [lastName, setLastName] = useState('')
  const [username, setUsername] = useState('')
  const [bio, setBio] = useState('')
  const [appendNumber, setAppendNumber] = useState(false)
  const [startNumber, setStartNumber] = useState(1)
  // CSV mode
  const [csvRows, setCsvRows] = useState([])  // [{first_name, last_name, bio}, ...]
  const csvRef = useRef(null)
  // photos (accumulating)
  const [photos, setPhotos] = useState([])    // File[]
  const photoRef = useRef(null)
  const [busy, setBusy] = useState(false)
  const [aiEstimate, setAiEstimate] = useState(null)
  // bio-only bulk edit (kept apart from the profile form so one run never
  // touches names or usernames)
  const [bioBulk, setBioBulk] = useState('')
  const [clearBio, setClearBio] = useState(false)

  const allChecked = ids.length === accounts.length && accounts.length > 0
  const toggleAll = () => setIds(allChecked ? [] : accounts.map((a) => a.id))
  const toggle = (id) => setIds((arr) => arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id])

  const missingNameIds = useMemo(
    () => accounts.filter((a) => !`${a.first_name || ''}${a.last_name || ''}`.trim()).map((a) => a.id),
    [accounts],
  )
  const missingUsernameIds = useMemo(
    () => accounts.filter((a) => !(a.username || '').trim()).map((a) => a.id),
    [accounts],
  )

  useEffect(() => {
    let alive = true
    const t = setTimeout(() => {
      Endpoints.aiProfileEstimate(ids)
        .then((r) => { if (alive) setAiEstimate(r) })
        .catch(() => { if (alive) setAiEstimate(null) })
    }, 250)
    return () => { alive = false; clearTimeout(t) }
  }, [ids])

  async function aiChangeProfiles() {
    if (!ids.length) { toast.error('Select accounts first'); return }
    if (!aiEstimate?.has_key) {
      toast.error('Add your AI API key in Settings ? AI provider first')
      return
    }
    const cost = Number(aiEstimate.estimated_cost_usd || 0)
    if (!confirm(
      `AI change name + username on ${ids.length} account(s)?\n\n` +
      `Estimated AI cost: ~$${cost.toFixed(4)}\n` +
      `Usernames are checked and retried up to 5 times per account.`
    )) return
    setBusy(true)
    await run(`AI profile change (${ids.length} accounts)`, (onEvent) =>
      Endpoints.bulkAiProfiles(ids, onEvent))
    setBusy(false)
    onDone?.()
  }

  // ----- CSV -----
  function loadCsv(e) {
    const file = e.target.files?.[0]; if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      const rows = parseCsv(String(reader.result || ''))
      setCsvRows(rows)
      toast.info(`Loaded ${rows.length} CSV rows`)
    }
    reader.onerror = () => toast.error('Failed to read CSV file')
    reader.readAsText(file)
    if (csvRef.current) csvRef.current.value = ''
  }
  function clearCsv() { setCsvRows([]) }

  async function applyProfile() {
    if (ids.length === 0) { toast.error('Pick accounts'); return }
    const usingCsv = csvRows.length > 0
    if (!usingCsv && !firstName && !lastName && !username && bio === '') {
      toast.error('Set at least one field, or load a CSV')
      return
    }
    if (!usingCsv && username && !appendNumber && ids.length > 1) {
      toast.error('Username must be unique. Enable "Append number" or use CSV for multiple accounts.')
      return
    }
    if (!confirm(`Apply profile changes to ${ids.length} accounts?` + (usingCsv ? ` (CSV will map first ${Math.min(ids.length, csvRows.length)} rows)` : ''))) return
    let per_account = null
    if (usingCsv) {
      per_account = {}
      ids.forEach((aid, i) => {
        const row = csvRows[i]
        if (!row) return
        per_account[String(aid)] = {
          first_name: row.first_name || null,
          last_name:  row.last_name  || null,
          username:   row.username   || null,
          bio:        row.bio        || null,
        }
      })
    }
    const payload = {
      account_ids: ids,
      first_name: usingCsv ? null : (firstName || null),
      last_name:  usingCsv ? null : (lastName || null),
      username:   usingCsv ? null : (username || null),
      bio:        usingCsv ? null : (bio === '' ? null : bio),
      append_number: !usingCsv && appendNumber,
      start_number: startNumber,
      per_account,
    }
    setBusy(true)
    await run(`Bulk Profile (${ids.length} accounts)`, (onEvent) => Endpoints.bulkProfile(payload, onEvent))
    setBusy(false)
    onDone?.()
  }

  async function applyBio() {
    if (ids.length === 0) { toast.error('Pick accounts'); return }
    const lines = bioBulk.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
    if (!clearBio && lines.length === 0) {
      toast.error('Write a bio, load a list, or tick clear')
      return
    }
    const tooLong = lines.find((line) => line.length > 70)
    if (tooLong) {
      toast.error(`Bio is ${tooLong.length}/70 characters: "${tooLong.slice(0, 24)}…"`)
      return
    }
    const what = clearBio
      ? 'Clear the bio'
      : lines.length > 1
        ? `Apply ${lines.length} bio line(s)`
        : 'Apply this bio'
    if (!confirm(`${what} on ${ids.length} account(s)?`)) return

    setBusy(true)
    await run(`Bulk bio (${ids.length} accounts)`, (onEvent) =>
      Endpoints.bulkBio({
        account_ids: ids,
        bios: lines.length > 1 ? lines : [],
        text: lines.length === 1 ? lines[0] : null,
        clear: clearBio,
      }, onEvent))
    setBusy(false)
    onDone?.()
  }

  // ----- PHOTOS -----
  function addPhotos(e) {
    const list = Array.from(e.target.files || [])
    if (!list.length) return
    setPhotos((cur) => [...cur, ...list])
    if (photoRef.current) photoRef.current.value = ''  // allow re-picking same files
    toast.info(`Added ${list.length} photos (total ${photos.length + list.length})`)
  }
  function removePhoto(i) { setPhotos((cur) => cur.filter((_, j) => j !== i)) }
  function clearPhotos() { setPhotos([]) }

  const isZipFile = (f) => /\.zip$/i.test(f.name || '')
  const imagePhotos = useMemo(() => photos.filter((f) => !isZipFile(f)), [photos])
  const zipFiles = useMemo(() => photos.filter(isZipFile), [photos])
  const photoThumbs = useMemo(
    () => imagePhotos.map((f) => ({ name: f.name, size: f.size, url: URL.createObjectURL(f) })),
    [imagePhotos]
  )

  // bio card preview state
  const bioLines = bioBulk.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
  const bioOver = bioLines.some((line) => line.length > 70)
  const bioLongest = bioLines.reduce((max, line) => Math.max(max, line.length), 0)

  async function applyPhoto() {
    if (photos.length === 0) { toast.error('Pick at least one photo or ZIP'); return }
    if (ids.length === 0) { toast.error('Pick accounts'); return }
    const hasZip = zipFiles.length > 0
    const usable = hasZip ? ids.length : Math.min(photos.length, ids.length)
    const extra = !hasZip && photos.length > ids.length ? ` (${photos.length - ids.length} extra photos ignored)` : ''
    const missing = !hasZip && ids.length > photos.length ? ` (${ids.length - photos.length} accounts skipped, no photo)` : ''
    if (!confirm(
      `Apply ${hasZip ? `ZIP photos (up to ${ids.length})` : `${usable} photo(s)`} to ${ids.length} accounts in order?${extra}${missing}\n\n` +
      (hasZip ? 'ZIP images are sorted by filename; extra images are ignored.' : '')
    )) return
    setBusy(true)
    await run(`Bulk Photo (${hasZip ? `ZIP ? ${ids.length}` : `${usable} of ${ids.length}`})`, (onEvent) => Endpoints.bulkPhoto(ids, photos, onEvent))
    setBusy(false)
    onDone?.()
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <div className="lg:col-span-2 space-y-4">
        <div
          className="nb-card p-5 overflow-hidden"
          style={{ background: 'linear-gradient(135deg, rgb(var(--accent-mint) / 0.42), rgb(var(--surface)) 55%, rgb(var(--accent-sky) / 0.28))' }}
        >
          <div className="flex items-start justify-between gap-3 flex-wrap">
            <div>
              <div className="micro-label">AI profile studio</div>
              <h3 className="display-title text-[22px] mt-1">Name + username, automatically</h3>
              <p className="text-[12px] text-muted mt-2 max-w-[62ch] leading-5">
                Names follow the account's phone country, existing names are replaced, duplicates are
                avoided, and usernames are derived from the generated name. Telegram availability
                checks and up to 5 username tries per account. Uses the AI provider model and key from Settings.
              </p>
            </div>
            <span className={'nb-badge ' + (aiEstimate?.has_key ? 'bg-brand-ok text-black' : 'bg-brand-warn text-black')}>
              {aiEstimate?.has_key ? 'AI key ready' : 'No AI key'}
            </span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-4">
            <div className="rounded-[12px] p-3" style={{ background: 'rgb(var(--surface) / 0.72)', border: '1px solid var(--hairline)' }}>
              <div className="micro-label">Selected</div>
              <div className="display-title text-[22px] mt-1 tabular-nums">{ids.length}</div>
            </div>
            <div className="rounded-[12px] p-3" style={{ background: 'rgb(var(--surface) / 0.72)', border: '1px solid var(--hairline)' }}>
              <div className="micro-label">Estimate</div>
              <div className="display-title text-[22px] mt-1 tabular-nums">
                ~${Number(aiEstimate?.estimated_cost_usd || 0).toFixed(4)}
              </div>
              <div className="text-[9px] text-muted font-mono">${Number(aiEstimate?.per_account_usd || 0).toFixed(5)}/account</div>
            </div>
            <div className="rounded-[12px] p-3" style={{ background: 'rgb(var(--surface) / 0.72)', border: '1px solid var(--hairline)' }}>
              <div className="micro-label">Username tries</div>
              <div className="display-title text-[22px] mt-1">5</div>
              <div className="text-[9px] text-muted">per account max</div>
            </div>
            <div className="rounded-[12px] p-3 min-w-0" style={{ background: 'rgb(var(--surface) / 0.72)', border: '1px solid var(--hairline)' }}>
              <div className="micro-label">Model</div>
              <div className="font-mono text-[11px] mt-2 truncate" title={aiEstimate?.model || ''}>
                {(aiEstimate?.model || 'AI model').split('/').pop()}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 mt-4 flex-wrap">
            <button
              className="nb-btn-pri"
              onClick={aiChangeProfiles}
              disabled={busy || ids.length === 0 || !aiEstimate?.has_key}
            >
              AI change ({ids.length})
            </button>
            <span className="text-[10px] text-muted">
              Existing names are also replaced. Name follows phone country; username follows the name.
            </span>
          </div>
          {!aiEstimate?.has_key && (
            <div className="nb-note nb-note-warn px-3 py-2 text-[11px] mt-3">
              Add a Vercel AI Gateway or OpenRouter key in Settings &gt; AI provider to enable AI changes.
            </div>
          )}
        </div>

        <div className="nb-card p-4">
          <h3 className="display-title text-[20px] mb-3">Bulk profile edit</h3>

          <div className="nb-card-sm p-4 mb-4 bg-paper">
            <div className="micro-label mb-2">CSV or TXT import, optional</div>
            <div className="flex items-center gap-2 flex-wrap">
              <input ref={csvRef} type="file" accept=".csv,.txt" onChange={loadCsv}
                className="text-xs file:nb-btn file:!py-1 file:!px-2" />
              {csvRows.length > 0 && (
                <>
                  <span className="text-xs font-bold">{csvRows.length} rows loaded</span>
                  <button className="nb-btn !py-0.5 !px-2 text-xs" onClick={clearCsv}>Clear</button>
                </>
              )}
            </div>
            <div className="text-[10px] opacity-60 mt-1">
              Format: each line = <code>firstname,lastname,username,bio</code> (tab or comma). Row N applies to selected account N.
              Any field can be blank to skip it. <b>Username must be unique</b> per account (Telegram rule) — taken ones are reported per account.
              {csvRows.length > 0 && firstName === '' && lastName === '' && bio === '' ? '' : ' When CSV is loaded, the fields below are ignored.'}
            </div>
            {csvRows.length > 0 && (
              <div className="mt-2 max-h-32 overflow-auto text-xs font-mono opacity-80">
                {csvRows.slice(0, 5).map((r, i) => (
                  <div key={i}>{i + 1}. {r.first_name} | {r.last_name} | {r.username ? '@' + r.username : '—'} | {r.bio.slice(0, 40)}</div>
                ))}
                {csvRows.length > 5 && <div>... +{csvRows.length - 5} more</div>}
              </div>
            )}
          </div>

          <div className={'grid grid-cols-1 sm:grid-cols-2 gap-3 ' + (csvRows.length > 0 ? 'opacity-50 pointer-events-none' : '')}>
            <label>
              <div className="micro-label mb-2">First name, same for all</div>
              <input className="nb-input" value={firstName} onChange={(e) => setFirstName(e.target.value)} placeholder="leave blank to skip" />
            </label>
            <label>
              <div className="micro-label mb-2">Last name, same for all</div>
              <input className="nb-input" value={lastName} onChange={(e) => setLastName(e.target.value)} placeholder="leave blank to skip" />
            </label>
            <label className="col-span-2">
              <div className="micro-label mb-2">Username, without @</div>
              <input className="nb-input" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="leave blank to skip" />
            <div className="text-[10px] text-muted mt-2">
                Must be unique per account. Use "Append number" below to auto-generate (e.g., myuser1, myuser2), or use CSV for custom usernames.
              </div>
            </label>
            <label className="col-span-2">
              <div className="micro-label mb-2">Bio, max 70</div>
              <textarea maxLength={70} className="nb-input" value={bio} onChange={(e) => setBio(e.target.value)} placeholder="leave blank to skip" />
            </label>
          </div>
          <label className={'flex items-center gap-2 mt-3 ' + (csvRows.length > 0 ? 'opacity-50 pointer-events-none' : '')}>
            <input type="checkbox" checked={appendNumber} onChange={(e) => setAppendNumber(e.target.checked)} />
            <span className="text-sm">Append number to first/last name{username ? ' and username' : ''} (e.g. "Family 1", "Family 2"{username ? `, "${username}1", "${username}2"` : ''})</span>
            {appendNumber && (
              <input type="number" min={1} className="nb-input !w-20 !py-1" value={startNumber}
                onChange={(e) => setStartNumber(Number(e.target.value) || 1)} />
            )}
          </label>

          <button className="nb-btn-pri mt-3" disabled={busy} onClick={applyProfile}>
            Apply profile to {ids.length}
            {csvRows.length > 0 && ids.length > 0 && (
              <span className="ml-1 opacity-70">(using CSV — {Math.min(ids.length, csvRows.length)} mapped)</span>
            )}
          </button>
        </div>

        <div className="nb-card p-4">
          <div className="flex items-start justify-between gap-3 flex-wrap mb-3">
            <div>
              <h3 className="display-title text-[20px]">Bulk bio</h3>
              <p className="text-[11px] text-muted mt-1 max-w-[62ch] leading-5">
                Bio only — names and usernames are left alone. Write one line per account in
                selection order, or a single line to use on everyone. Telegram allows 70 characters.
              </p>
            </div>
            <span className={'nb-badge text-black ' + (bioOver ? 'bg-brand-err' : 'bg-brand-ok')}>
              {bioLines.length} line(s) / {ids.length} selected
            </span>
          </div>

          <textarea
            className="nb-input font-mono text-[12px]"
            rows={5}
            value={bioBulk}
            onChange={(e) => setBioBulk(e.target.value)}
            placeholder={'One bio per line, e.g.\nCrypto trader | DM for collab\nJust here for the news\nMarketing guy, based in Dhaka'}
            disabled={busy}
          />

          <div className="flex items-center gap-3 mt-2 flex-wrap text-[11px]">
            <span className={bioOver ? 'text-brand-err font-medium' : 'text-muted'}>
              longest line: {bioLongest}/70
            </span>
            {bioLines.length > 1 && ids.length > bioLines.length && (
              <span className="text-muted">
                only {bioLines.length} line(s) for {ids.length} accounts — lines repeat in order
              </span>
            )}
            <label className="flex items-center gap-1.5 ml-auto">
              <input
                type="checkbox"
                checked={clearBio}
                onChange={(e) => setClearBio(e.target.checked)}
                disabled={busy}
              />
              Clear bio instead
            </label>
          </div>

          <button
            className="nb-btn-pri mt-3"
            disabled={busy || (!clearBio && bioLines.length === 0) || bioOver}
            onClick={applyBio}
          >
            {clearBio ? `Clear bio on ${ids.length}` : `Apply bio to ${ids.length}`}
          </button>
        </div>

        <div className="nb-card p-4">
          <h3 className="display-title text-[20px] mb-3">Bulk profile photo</h3>
          <div className="flex items-center gap-2 mb-3 flex-wrap">
            <input ref={photoRef} type="file" accept=".zip,image/*" multiple onChange={addPhotos}
              className="text-xs file:nb-btn file:!py-1 file:!px-2" />
            <button className="nb-btn !py-1 !px-2 text-xs" disabled={photos.length === 0} onClick={clearPhotos}>
              Clear all
            </button>
            <div className="text-xs ml-auto">
              <span className="font-bold">{photos.length}</span> photos •{' '}
              <span className="font-bold">{ids.length}</span> accounts
              {photos.length > 0 && ids.length > 0 && (
                <span className={'ml-2 nb-badge text-black ' + (photos.length >= ids.length ? 'bg-brand-ok' : 'bg-brand-warn')}>
                  {photos.length >= ids.length ? 'enough' : `need ${ids.length - photos.length} more`}
                </span>
              )}
            </div>
          </div>
          <div className="text-[11px] text-muted mb-3">
            Pick photos in batches (click "Choose Files" repeatedly to accumulate). Photo #1 → account #1, photo #2 → account #2, etc. Extra photos are ignored; if there are fewer photos than accounts, the remaining accounts are skipped.
          </div>
          {photos.length > 0 && (
            <div className="grid grid-cols-6 sm:grid-cols-8 gap-2 mb-3 max-h-72 overflow-auto p-2 bg-paper border border-[color:var(--hairline)] rounded-[12px]">
              {photoThumbs.map((p, i) => (
                <div key={i} className="relative group">
                  <img src={p.url} alt={p.name} className="w-full aspect-square object-cover border border-[color:var(--hairline)]" />
                  <span className="absolute top-0 left-0 bg-ink text-paper text-[10px] font-mono px-1 rounded-br-[6px]">{i + 1}</span>
                  <button onClick={() => removePhoto(i)}
                    className="absolute top-0 right-0 bg-brand-err text-black text-[10px] font-bold px-1 opacity-0 group-hover:opacity-100 transition">
                    ✕
                  </button>
                </div>
              ))}
            </div>
          )}
          <button className="nb-btn-pri" disabled={busy || photos.length === 0 || ids.length === 0} onClick={applyPhoto}>
            Apply photos to {zipFiles.length > 0 ? `up to ${ids.length}` : `${Math.min(photos.length, ids.length)} of ${ids.length}`} accounts
          </button>
        </div>
      </div>

      <div className="nb-card p-4 h-fit">
        <h3 className="display-title text-[20px] mb-3">Pick accounts</h3>
        <label className="flex items-center gap-2 mb-2">
          <input type="checkbox" checked={allChecked} onChange={toggleAll} />
          <span className="font-bold text-sm">Select all ({accounts.length})</span>
        </label>
        <div className="grid grid-cols-1 gap-1.5 mb-3">
          <button
            className="nb-btn !justify-between !py-1.5 !px-2.5 !text-[10px]"
            onClick={() => setIds(missingNameIds)}
            disabled={missingNameIds.length === 0}
          >
            <span>Select missing name</span>
            <span className="font-mono">{missingNameIds.length}</span>
          </button>
          <button
            className="nb-btn !justify-between !py-1.5 !px-2.5 !text-[10px]"
            onClick={() => setIds(missingUsernameIds)}
            disabled={missingUsernameIds.length === 0}
          >
            <span>Select missing username</span>
            <span className="font-mono">{missingUsernameIds.length}</span>
          </button>
        </div>
        <div className="text-[10px] text-muted mb-2">
          Order matters: row N of CSV / photo #N maps to account #N (top to bottom of this list).
        </div>
        <div className="space-y-1 max-h-[60vh] overflow-auto">
          {accounts.map((a, i) => (
            <label key={a.id} className="flex items-center gap-2 p-1 cursor-pointer hover:bg-zinc-100 dark:hover:bg-zinc-800">
              <input type="checkbox" checked={ids.includes(a.id)} onChange={() => toggle(a.id)} />
              <span className="text-[10px] opacity-50 font-mono w-5">{ids.indexOf(a.id) + 1 || ''}</span>
              <span className="text-sm truncate flex-1">{(a.first_name + ' ' + a.last_name).trim() || a.phone}</span>
              <span className="text-xs opacity-60 font-mono">{a.status === 'connected' ? '●' : '○'}</span>
            </label>
          ))}
        </div>
      </div>

      <ProgressModal progress={progress} onClose={close} />
    </div>
  )
}
