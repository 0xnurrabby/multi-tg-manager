import { useState } from 'react'
import { MESSAGE_PACK_TYPES, renderMessagePack } from '../../lib/reportMessages'

export default function ReportMessagePack({ onLoad, disabled = false }) {
  const [pack, setPack] = useState('bot')
  const [amount, setAmount] = useState('10 USDT')
  const [date, setDate] = useState('')
  const [txid, setTxid] = useState('')
  const [bot, setBot] = useState('@BGT_Wallet_bot')
  const [channel, setChannel] = useState('@BGTUpdate')
  const [support, setSupport] = useState('@FunderBGT')
  const [loaded, setLoaded] = useState(false)

  function loadPack() {
    const text = renderMessagePack(pack, { amount, date, txid, bot, channel, support })
    onLoad(text)
    setLoaded(true)
  }

  return (
    <div className="nb-card-sm p-3 mt-3">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="micro-label">Message pack</span>
        <span className="text-[10px] text-muted">25 unique variations, ready to send</span>
        {loaded && <span className="nb-badge bg-brand-ok text-black ml-auto">loaded</span>}
      </div>

      <div className="flex gap-1 mt-2">
        {MESSAGE_PACK_TYPES.map((type) => (
          <button
            key={type.value}
            type="button"
            className={'nb-tab flex-1 !py-1 text-xs ' + (pack === type.value ? 'nb-tab-active' : '')}
            onClick={() => { setPack(type.value); setLoaded(false) }}
            disabled={disabled}
          >
            {type.label}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-2 gap-2 mt-2">
        <label className="text-[10px] text-muted">
          Amount
          <input
            className="nb-input !py-1 text-[11px] mt-0.5"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="10 USDT"
            disabled={disabled}
          />
        </label>
        <label className="text-[10px] text-muted">
          Date
          <input
            className="nb-input !py-1 text-[11px] mt-0.5"
            value={date}
            onChange={(e) => setDate(e.target.value)}
            placeholder="30 Nov 2026"
            disabled={disabled}
          />
        </label>
        <label className="text-[10px] text-muted col-span-2">
          Transaction ID (optional)
          <input
            className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
            value={txid}
            onChange={(e) => setTxid(e.target.value)}
            placeholder="0x… or exchange withdrawal ID"
            disabled={disabled}
          />
        </label>
        <label className="text-[10px] text-muted">
          Bot
          <input
            className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
            value={bot}
            onChange={(e) => setBot(e.target.value)}
            disabled={disabled}
          />
        </label>
        <label className="text-[10px] text-muted">
          Channel
          <input
            className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
            value={channel}
            onChange={(e) => setChannel(e.target.value)}
            disabled={disabled}
          />
        </label>
        <label className="text-[10px] text-muted col-span-2">
          Support / personal
          <input
            className="nb-input !py-1 text-[11px] mt-0.5 font-mono"
            value={support}
            onChange={(e) => setSupport(e.target.value)}
            disabled={disabled}
          />
        </label>
      </div>

      <button
        type="button"
        className="nb-btn !py-1.5 !px-3 text-xs mt-2 w-full"
        onClick={loadPack}
        disabled={disabled}
      >
        Load 25 {pack} messages
      </button>
      <div className="text-[9px] text-muted mt-1">
        This replaces the text area. Edit anything that is not true — never add facts you cannot prove.
      </div>
    </div>
  )
}
