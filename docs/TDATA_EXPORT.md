# Tdata export

The **Tdata** tab turns your account list into sale-ready bundles without ever
inventing account data.

## Two ways to get tdata

1. **Fast path** — *Auto-convert* rebuilds the folder offline from the stored
   Telethon session with `tgconvertor`. No Telegram Desktop, no login code, no
   SMS. It reuses the account's existing auth key, so the result is a real,
   working tdata folder.
2. **Manual path** — export the folder from Telegram Desktop and point the tab
   at it.

Both end in the same validated zip. Nothing is hand-written: if `key_datas`
were faked, the buyer would fail to log in and open a dispute.

## Fast path

1. Make sure the account has connected at least once so its Telegram user id is
   known (the converter needs it).
2. Tdata tab → `2FA off` tab (or any tab, 2FA is not required for conversion)
   → select accounts → **⚡ Auto-convert**.
3. The folders land in `backend/sessions/tdata_exports/source/<phone>/tdata/`
   and the source path fills in automatically.
4. Press **Build zip**.

Notes:

- Conversion is offline and only reads the session's auth key.
- The folder holds **the same key this app uses**. After a sale, remove the
  account from the manager, otherwise you and the buyer share one login.
- **Clear converted** wipes that source folder.
- Requires `tgconvertor[tdata]` (already in `backend/requirements.txt`).

## Manual path

1. **Turn 2FA off** on the accounts you want to sell (Tdata → `2FA on` tab →
   select → *Turn off 2FA*). AccsMarket requires Telegram accounts without 2FA.
2. **Create the tdata** per account:
   - Open Telegram Desktop (portable build).
   - Enter the phone number. The login code arrives in the account's existing
     session (the `777000` service message), not by SMS.
   - Enter the code, then the 2FA password from the app.
   - Close Telegram Desktop completely (it must not be running while copying).
   - Copy its `tdata` folder into one normal folder per account.
3. **Arrange the source folder** so each account has its own subfolder named
   after the phone number:

   ```text
   C:\Users\you\desktop-tdata\
     +8801712345678\
       tdata\
         key_datas
         D877F783D5D3EF8C\
     +8801812345678\
       tdata\
         key_datas
   ```

   Both `+88...\tdata\key_datas` and `+88...\key_datas` layouts are accepted.
   A single `Telegram Desktop\tdata` level is accepted too.
4. **Scan** the folder. Every row shows `ready`, `no_account` (phone number not
   in this app) or `not_tdata` (no `key_datas` found).
5. **Build zip** for the selected accounts. The result lands in
   `backend/sessions/tdata_exports/` and can be downloaded from the same card.

## AccsMarket needs one link per account

Their upload box takes **one link per line**, so each product must be its own
archive. Tick **One zip per account** before *Build zip*: the download is a
bundle that contains

```text
+573103248163.zip
+573103248164.zip
... one per account
```

Extract it, upload every `.zip` to your file hosting, then paste the public
links into the supply box, one per line. Keep the file name as the phone
number so the account ID stays visible in the link.

### Publishing straight from the tab

**Upload to catbox.moe** does the whole last step: it builds one zip per
selected account, uploads each one, and writes two files:

- `supply_<time>.txt` — one direct link per line (paste this into AccsMarket)
- `links_<time>.tsv` — phone number + link

Both are downloadable from the same card, or copy the links from the textarea.
Uploads run one by one with a small delay because catbox rate-limits bursts.
Every link is a live login: keep them private and delete the files once the
stock is sold.

## What the zip contains

```text
tg_tdata_YYYYMMDD_HHMMSS.zip
  accounts.txt
  +8801712345678/
    key_datas
    D877F783D5D3EF8C/...
```

`accounts.txt` uses one line per account, colon separated:

```text
+8801712345678:-
+8801812345678:-
```

`-` means "no 2FA password". Tick *Write the saved 2FA password* to put the
password remembered at login into that column instead (useful if you plan to
re-enable 2FA after the sale).

## Validation rules applied before writing

- Folder name must normalise to the account's phone number (`+88017...`).
- `key_datas` must exist directly in the folder (or in its `tdata/` child).
- 2FA must be off for the account (`has_2fa = false`), otherwise the account is
  listed as **blocked** and skipped.
- Duplicate phone numbers are written once.
- Archives are written to `sessions/tdata_exports/`, which is gitignored.

## AccsMarket listing notes

The marketplace asks you to disclose two things in the description:

- `Accounts may have been previously used` — because warm-up joined channels.
- `Accounts are e-mail verified, e-mail is not included` — only when that is the
  truth.

Also remember:

- `Softreg` subcategory for accounts younger than 3 months; `Aged` needs 3+
  months and the registration year.
- One application must be worth at least **$15** total (`price × quantity`).
- Account age must come from the oldest `777000` message. The tab only shows
  `1mo+` when that date exists; it never uses the row's `created_at`.

## Security

A tdata folder is a live Telegram login. Treat every zip like a password:

- Keep it on this machine, upload only to AccsMarket, then delete it
  (**Saved archives → Del**).
- Never email it, put it in cloud storage, or commit it to git.
- After a sale, remove the account from this app before handing over the zip.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/tdata/overview` | Counts + per-account age/2FA state |
| POST | `/api/tdata/convert` | Offline session → tdata (NDJSON progress) |
| DELETE | `/api/tdata/source` | Wipe the converted source folder |
| POST | `/api/tdata/scan` | Validate a source folder |
| POST | `/api/tdata/export` | Build the zip |
| GET | `/api/tdata/exports` | List built archives |
| GET | `/api/tdata/exports/{name}` | Download one archive |
| DELETE | `/api/tdata/exports/{name}` | Delete one archive |
| POST | `/api/bulk/bio` | Bio-only bulk edit (same text, list, or clear) |
