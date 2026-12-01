# Report tab

A mass-report workflow that keeps every account on its own proxy and paces the
queue like a human. It is built into the **Report** tab (between Operations and
Insights) and is intentionally separate from the existing bulk-stream helpers.

## What it does

1. Resolves the target (`@username`, `t.me/...`, `t.me/channel/123`, `tg://`,
   or a numeric id) with `contacts.ResolveUsername` / `channels.GetFullChannel`.
2. Reads the latest 1–2 messages as a warm-up, waits 3–7 seconds, then reports.
3. Uses `messages.report` for a specific post and `account.reportPeer` for a
   profile, bot, group or channel.
4. Reports through a dedicated proxy client with `receive_updates=False` and
   `catch_up=False`, so there is no background sync over the proxy.
5. Puts the account back online on its normal connection afterwards.

## Files

| File | Role |
| --- | --- |
| `frontend/src/tabs/ReportTab.jsx` | Tab orchestration, filters, start/stop controls, polling |
| `frontend/src/components/report/ReportAccountPicker.jsx` | Connected-only account picker with age/2FA filters |
| `frontend/src/components/report/ReportTargetCard.jsx` | Target, reason, spintax, proof note |
| `frontend/src/components/report/ReportProxyCard.jsx` | Proxy pool, sticky template, IP test |
| `frontend/src/components/report/ReportMonitor.jsx` | Progress, stats, live log table |
| `frontend/src/components/report/ReportHistory.jsx` | Campaign history + 24h cooldowns |
| `frontend/src/lib/report.js` | Target preview, filters, spintax count, status tones |
| `backend/app/reporting.py` | Parser, proxy binding, Telethon warm-up/report, run engine |
| `backend/app/routers/reports.py` | `/api/reports/*` endpoints |
| `backend/app/models.py` | `report_campaigns`, `report_logs`, `report_cooldowns` |

## Setup

`python-socks` is required for SOCKS5/HTTP proxies:

```bash
backend\.venv\Scripts\python.exe -m pip install "python-socks[asyncio]>=2.4.4"
```

It is already listed in `backend/requirements.txt`, and `start.bat` checks for
it before starting.

## Proxy formats

The pool accepts one proxy per line:

```text
socks5://user:pass@gw.dataimpulse.com:823
socks5h://user:pass@host:port
http://user:pass@host:port
host:port:user:pass          # DataImpulse host:port:user:pass form
user:pass@host:port          # defaults to socks5
```

A **sticky template** gives each account a unique session automatically. It must
contain `{id}` or `{session}`:

```text
socks5://user-session-{id}:pass@host:port
```

### DataImpulse

The easiest path is the **DataImpulse gateway** tab inside the proxy card:
save the dashboard login/password once, then every campaign uses it. The app
adds `__sessid.rpt<account-id>` (and optional `__cr.<country>;`) automatically,
so each account gets its own sticky session. The password is stored only on the
backend and is never returned to the browser.

Manual format is still supported. Use the login/password from the DataImpulse
dashboard and append `__sessid.{id}` to the login:

```text
http://LOGIN__sessid.{id}:PASSWORD@gw.dataimpulse.com:823
```

- Port `823` = HTTP/HTTPS, port `824` = SOCKS5.
- Add `__cr.bd` (or another country code) before `;sessid` if you want a
  specific country: `LOGIN__cr.bd;sessid.{id}`.
- `sessid` keeps one IP for roughly 30 minutes. The report engine still checks
  the real exit IP and skips a duplicate, so two accounts never share one IP.
- With one DataImpulse credential you need the **sticky template** field or the
  **DataImpulse gateway** mode (not a pool of repeated lines); `{id}` becomes
  `rpt<account-id>`.

`{id}` / `{session}` become `rpt<account-id>`, `{account}` is the numeric id,
`{phone}` is the digits-only phone and `{rand}` is a random token.

The engine enforces two layers of 1-to-1 binding:

- unique proxy lines (or unique template sessions) before the run starts;
- unique **real exit IPs** while running — a duplicate IP skips that account.

## Safety model

- **FloodWait / PeerFlood:** the account is marked for a 24-hour cooldown in
  `report_cooldowns`; it is skipped until the cooldown expires.
- **Circuit breaker:** 3 consecutive failures or rate limits pause the queue and
  show a red banner. `Resume` clears the breaker.
- **Concurrency:** capped at 3 workers.
- **Jitter:** per-worker random delay (default 15–45 seconds).
- **Fingerprint:** a new proxied client copies `device_model`, `system_version`,
  `app_version`, `lang_code` and `system_lang_code` from the account's existing
  client, so no generic defaults are forced.
- **Duplicate guard:** a successful report is stored with a normalised target
  key; later campaigns skip the same account+target. Dry runs never count.
- **Exclusive accounts:** an account cannot be in two active campaigns at once.

## Reasons

| UI | MTProto reason |
| --- | --- |
| Spam | `InputReportReasonSpam` |
| Fake Account / Impersonation | `InputReportReasonFake` |
| Scam / Fraud | `InputReportReasonFake` (same as the official apps) |
| Illegal Content | `InputReportReasonIllegalDrugs` |
| Other | `InputReportReasonOther` |

## API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/reports/proxy/test` | Test up to 50 proxies and return their exit IP |
| POST | `/api/reports/start` | Start a campaign (returns a live snapshot) |
| GET | `/api/reports/runs/{run_id}` | Poll progress + logs |
| POST | `/api/reports/runs/{run_id}/pause` | Pause after active accounts finish |
| POST | `/api/reports/runs/{run_id}/resume` | Resume / clear the breaker |
| POST | `/api/reports/runs/{run_id}/stop` | Emergency stop (cancels the queue) |
| GET | `/api/reports/history` | Campaign history |
| GET | `/api/reports/cooldowns` | Accounts in 24h cooldown |
| DELETE | `/api/reports/cooldowns/{account_id}` | Clear one cooldown |
| GET | `/api/reports/target_history?target=...` | Accounts that already reported a target |

## Limitations

- Telegram does not expose a registration date; account age in the picker uses
  the oldest `777000` service message (same as the rest of the app).
- Private invite links (`t.me/+...`) can only be reported by an account that is
  already a member. Public `@username` / `t.me/channel/123` links work directly.
- `t.me/c/<id>/<msg>` links need the account to have the channel access hash in
  its session (normally true after joining once).
- An actual report is never sent in **Dry run** mode; it only resolves, reads and
  waits like a real report would.
