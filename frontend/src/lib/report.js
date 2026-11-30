import { ageTimestamp, sortByAge } from './util'

export const REPORT_REASONS = [
  { value: 'spam', label: 'Spam' },
  { value: 'fake', label: 'Fake Account / Impersonation' },
  { value: 'scam', label: 'Scam / Fraud' },
  { value: 'illegal', label: 'Illegal Content' },
  { value: 'other', label: 'Other' },
]

export const MIN_AGE_OPTIONS = [
  { value: 0, label: 'Any age' },
  { value: 365, label: '1Y+' },
  { value: 730, label: '2Y+' },
  { value: 1095, label: '3Y+' },
  { value: 1825, label: '5Y+' },
]

export const TWOFA_OPTIONS = [
  { value: 'any', label: '2FA: any' },
  { value: 'on', label: '2FA on' },
  { value: 'off', label: '2FA off' },
]

export const ACTIVE_RUN_STATES = new Set(['running', 'paused'])

export function splitProxyLines(text) {
  return (text || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
}

// A sticky template gives every account its own proxy, so capacity is unlimited.
export function proxyCapacity(lines, template) {
  if ((template || '').trim()) return Infinity
  return new Set(lines).size
}

export function spintaxVariationCount(text) {
  const lines = (text || '').split('\n').map((line) => line.trim()).filter(Boolean)
  if (!lines.length) return 0
  let total = 0
  for (const line of lines) {
    let combinations = 1
    for (const match of line.matchAll(/\{([^{}]*)\}/g)) {
      const options = match[1].split('|').filter((part) => part.trim())
      combinations *= Math.max(1, options.length)
      if (combinations > 10000) break
    }
    total += combinations
    if (total > 10000) return 10000
  }
  return total
}

export function describeTarget(input) {
  const value = (input || '').trim()
  if (!value) return null

  const privatePost = value.match(/(?:t\.me|telegram\.me)\/c\/(\d+)\/(\d+)/i)
  if (privatePost) {
    return { kind: 'message', label: `Post report · /c/${privatePost[1]} #${privatePost[2]}` }
  }
  const post = value.match(/(?:t\.me|telegram\.me|telegram\.dog)\/(?:s\/)?([A-Za-z][A-Za-z0-9_]{2,31})\/(\d+)/i)
  if (post) {
    return { kind: 'message', label: `Post report · @${post[1]} #${post[2]}` }
  }
  if (/(?:t\.me|telegram\.me)\/(?:\+|joinchat\/)/i.test(value)) {
    return { kind: 'invite', label: 'Private invite link' }
  }
  const linkName = value.match(/^(?:https?:\/\/)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)\/([A-Za-z][A-Za-z0-9_]{2,31})\/?$/i)
  if (linkName) return { kind: 'peer', label: `Peer report · @${linkName[1]}` }
  const bareName = value.match(/^@?([A-Za-z][A-Za-z0-9_]{2,31})$/)
  if (bareName) return { kind: 'peer', label: `Peer report · @${bareName[1]}` }
  if (/^-\d{5,}$/.test(value)) return { kind: 'peer', label: `Peer report · ${value}` }
  if (/^\d{5,}$/.test(value)) return { kind: 'peer', label: `Peer report · user ${value}` }
  return { kind: 'unknown', label: 'Unrecognised target' }
}

export function filterReportAccounts(accounts, filters = {}) {
  const needle = (filters.search || '').trim().toLowerCase()
  const minAgeDays = Number(filters.minAgeDays || 0)
  const cutoff = minAgeDays > 0 ? Date.now() - minAgeDays * 86400000 : null
  const twofa = filters.twofa || 'any'

  return sortByAge((accounts || []).filter((account) => {
    if (account.status !== 'connected') return false
    if (twofa === 'on' && !account.has_2fa) return false
    if (twofa === 'off' && account.has_2fa) return false
    if (cutoff !== null && ageTimestamp(account) > cutoff) return false
    if (needle) {
      const haystack = `${account.first_name || ''} ${account.last_name || ''} ${account.username || ''} ${account.phone || ''}`.toLowerCase()
      if (!haystack.includes(needle)) return false
    }
    return true
  }))
}

export function reportStatus(status) {
  switch (status) {
    case 'ok':
      return { label: 'Success', badge: 'bg-brand-ok text-black' }
    case 'cooling':
      return { label: 'FloodWait · cooling', badge: 'bg-brand-warn text-black' }
    case 'failed':
      return { label: 'Error', badge: 'bg-brand-err text-black' }
    case 'skipped':
      return { label: 'Skipped', badge: 'bg-white text-ink' }
    default:
      return { label: status || '—', badge: 'bg-white text-ink' }
  }
}

export function campaignRunLabel(status) {
  switch (status) {
    case 'running':
      return 'bg-brand-info text-black'
    case 'paused':
      return 'bg-brand-warn text-black'
    case 'completed':
      return 'bg-brand-ok text-black'
    case 'stopped':
      return 'bg-brand-err text-black'
    case 'interrupted':
      return 'bg-brand-err text-black'
    default:
      return 'bg-white text-ink'
  }
}
