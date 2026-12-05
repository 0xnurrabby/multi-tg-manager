import { useMemo, useState } from 'react'
import { Endpoints } from '../lib/api'
import { useToast } from '../lib/toast.jsx'
import { useBulkProgress } from '../lib/useBulkProgress'
import AccountAvatar from './AccountAvatar'
import ProgressModal from './ProgressModal'

function nameOf(a) {
  return `${a.first_name || ''} ${a.last_name || ''}`.trim() || a.phone
}

// Telegram Stars overview: total, per-account balances, one paid reaction per
// account to a channel post (the channel decides the price, not this app).
export default function StarsModal({ accounts, onClose, onRefresh }) {
  const toast = useToast()
  const { progress, run, close } = useBulkProgress()
  const [query, setQuery] = useState('')
  const [ids, setIds] = useState([])
  const [post, setPost] = useState('')
  const [amount, setAmount] = useState('1')
  const [sendAll, setSendAll] = useState(false)
  const [busy, setBusy] = useState(false)

  const total = useMemo(
    () => accounts.reduce((sum, a) => sum + (a.stars_balance || 0), 0),
    [accounts],
  )
  const giftTotal = useMemo(
    () => accounts.reduce((sum, a) => sum + (a.gifts_stars || 0), 0),
    [accounts],
  )
  const giftConvertible = useMemo(
    () => accounts.reduce((sum, a) => sum + (a.gifts_convertible || 0), 0),
    [accounts],
  )
  const withStars = useMemo(
    () => accounts.filter((a) => (a.stars_balance || 0) > 0 || (a.gifts_stars || 0) > 0),
    [accounts],
  )

  const list = useMemo(() => {
    const q = query.trim().toLowerCase()
    const base = q
      ? accounts.filter((a) =>
          `${a.first_name} ${a.last_name} ${a.phone} ${a.username}`.toLowerCase().includes(q))
      : withStars
    return base
      .slice()
      .sort((a, b) => (b.stars_balance || 0) - (a.stars_balance || 0))
      .slice(0, 300)
  }, [accounts, query, withStars])

  const selected = useMemo(
    () => accounts.filter((a) => ids.includes(a.id)),
    [accounts, ids],
  )
  const selectedTotal = selected.reduce((sum, a) => sum + (a.stars_balance || 0), 0)
  const selectedGifts = selected.reduce((sum, a) => sum + (a.gifts_stars || 0), 0)

  function toggle(id) {
    setIds((arr) => (arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]))
  }

  async function scanAll() {
    setBusy(true)
    try {
      await run('Scan star balances', (onEvent) => Endpoints.starsScan([], onEvent))
      onRefresh?.()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setBusy(false)
    }
  }

  async function convertGifts() {
    if (!ids.length) return toast.error('Select at least one account')
    if (!confirm(
      `Convert every convertible gift on ${ids.length} account(s) into stars?\n\n` +
      'Unique gifts cannot be converted and are skipped. This cannot be undone.',
    )) return
    setBusy(true)
    try {
      await run(`Convert gifts (${ids.length})`, (onEvent) => Endpoints.starsConvertGifts(ids, onEvent))
      onRefresh?.()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setBusy(false)
    }
  }

  async function sendStars() {
    if (!ids.length) return toast.error('Select at least one account')
    if (!post.trim()) return toast.error('Paste a channel post link')
    const count = Math.max(1, Number(amount) || 1)
    const total = sendAll
      ? selectedTotal
      : selected.reduce((sum, a) => sum + Math.min(count, a.stars_balance || 0), 0)
    if (!confirm(
      `Send a paid reaction from ${ids.length} account(s) to:\n${post.trim()}\n\n` +
      (sendAll ? 'Each account sends its whole balance.' : `${count}★ per account.`) +
      ` Total about ${total}★.\n\n` +
      'Only works on channels with paid reactions enabled. This cannot be undone.',
    )) return
    setBusy(true)
    try {
      await run(`Send stars (${ids.length})`, (onEvent) =>
        Endpoints.starsSend(ids, post.trim(), { count, send_all: sendAll }, onEvent))
      onRefresh?.()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[900] bg-ink/40 flex items-center justify-center p-4">
      <div className="nb-card w-full max-w-3xl p-5 rise max-h-[88vh] flex flex-col">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="micro-label">Telegram Stars</div>
            <h2 className="display-title text-[24px] mt-1">
              {total.toLocaleString()} <span className="text-muted text-[15px]">stars in total</span>
            </h2>
            <div className="text-[11px] text-muted mt-1">
              {withStars.length} account(s) hold stars or gifts · cached from the last scan
            </div>
            <div className="text-[11px] mt-1 flex gap-1 flex-wrap">
              <span className="nb-badge bg-brand-ok text-black">🎁 {giftTotal.toLocaleString()} ★ in gifts</span>
              <span className="nb-badge bg-brand-warn text-black">
                {giftConvertible.toLocaleString()} ★ convertible
              </span>
            </div>
          </div>
          <div className="flex gap-2 flex-wrap justify-end">
            <button className="nb-btn !py-1.5 !px-3 text-xs" onClick={scanAll} disabled={busy}>
              {busy ? 'Working…' : 'Scan balances'}
            </button>
            <button
              className="nb-btn-pri !py-1.5 !px-3 text-xs"
              onClick={convertGifts}
              disabled={busy || !ids.length}
              title="Convert every convertible gift on the selected accounts"
            >
              Convert gifts{ids.length ? ` (${ids.length})` : ''}
            </button>
            <button className="nb-btn !py-1.5 !px-3 text-xs" onClick={onClose}>Close</button>
          </div>
        </div>

        <input
          className="nb-input mt-3"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search name, phone or @username…"
        />

        <div className="mt-2 min-h-0 flex-1 overflow-y-auto pr-1 space-y-1">
          {list.map((a) => (
            <label
              key={a.id}
              className={
                'nb-card-sm px-2.5 py-2 flex items-center gap-2.5 cursor-pointer ' +
                (ids.includes(a.id) ? 'ring-1 ring-[color:var(--ink)]' : '')
              }
            >
              <input type="checkbox" checked={ids.includes(a.id)} onChange={() => toggle(a.id)} />
              <AccountAvatar account={a} size={30} />
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium truncate">{nameOf(a)}</div>
                <div className="text-[10px] font-mono text-muted truncate">
                  {a.phone}{a.username ? ` · @${a.username}` : ''}
                </div>
              </div>
              {!!a.gifts_stars && (
                <span
                  className="nb-badge bg-brand-warn text-black shrink-0"
                  title={`${a.gifts_count || 0} gift(s) · ${a.gifts_convertible || 0}★ still convertible`}
                >
                  🎁 {a.gifts_stars.toLocaleString()}★
                </span>
              )}
              <span
                className={
                  'nb-badge text-black shrink-0 ' +
                  ((a.stars_balance || 0) > 0 ? 'bg-brand-ok' : 'bg-[rgb(var(--ink)/0.08)]')
                }
              >
                {(a.stars_balance || 0).toLocaleString()} ★
              </span>
            </label>
          ))}
          {!list.length && (
            <div className="text-sm text-muted py-8 text-center">
              No account has stars yet — press <b>Scan balances</b>.
            </div>
          )}
        </div>

        <div className="border-t border-[color:var(--hairline)] mt-3 pt-3 shrink-0">
          <div className="flex items-center justify-between text-[11px] text-muted mb-2">
            <span>
              {ids.length} selected · {selectedTotal.toLocaleString()} ★
              {selectedGifts > 0 ? ` + 🎁 ${selectedGifts.toLocaleString()}★` : ''}
            </span>
            {ids.length > 0 && (
              <button className="nb-btn !py-0.5 !px-2 text-[10px]" onClick={() => setIds([])}>
                Clear
              </button>
            )}
          </div>
          <input
            className="nb-input w-full"
            value={post}
            onChange={(e) => setPost(e.target.value)}
            placeholder="https://t.me/channel/123  (post that accepts paid reactions)"
          />
          <div className="flex flex-col sm:flex-row gap-2 mt-2 items-center">
            <label className="text-[11px] text-muted flex items-center gap-1.5 shrink-0">
              Stars per account
              <input
                type="number"
                min={1}
                className="nb-input !w-20 !py-1 text-[12px]"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                disabled={sendAll}
              />
            </label>
            <label className="text-[11px] flex items-center gap-1.5 shrink-0">
              <input
                type="checkbox"
                checked={sendAll}
                onChange={(e) => setSendAll(e.target.checked)}
              />
              send whole balance
            </label>
            <button
              className="nb-btn-pri sm:ml-auto"
              onClick={sendStars}
              disabled={busy || !ids.length || !post.trim()}
            >
              Send {sendAll ? `${selectedTotal}★` : `${Math.max(1, Number(amount) || 1) * ids.length}★`}
            </button>
          </div>
          <div className="text-[10px] text-muted mt-2 leading-4">
            A paid reaction can carry any number of stars (<code>messages.sendPaidReaction</code>),
            but the channel must have <b>paid reactions enabled</b> — otherwise Telegram rejects
            the send. One reaction per account per post. Gifts can only be converted to stars
            within <b>7 days</b> of arriving; older ones keep their value but cannot be converted.
            The balance shown is a cache; scan again after sending.
          </div>
        </div>
      </div>

      <ProgressModal progress={progress} onClose={close} />
    </div>
  )
}
