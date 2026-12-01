import { describeTarget, REPORT_REASONS, spintaxVariationCount } from '../../lib/report'
import ReportMessagePack from './ReportMessagePack.jsx'

const KIND_LABEL = {
  peer: 'Peer report',
  message: 'Post / message report',
  invite: 'Invite link',
  unknown: 'Unknown',
}

export default function ReportTargetCard({
  target,
  onTarget,
  reason,
  onReason,
  messages,
  onMessages,
  note,
  onNote,
  disabled = false,
}) {
  const parsed = describeTarget(target)
  const variations = spintaxVariationCount(messages)

  return (
    <section className="nb-card p-5">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div>
          <div className="micro-label">02 · Target & reason</div>
          <h2 className="display-title text-[22px] mt-1">What are we reporting?</h2>
        </div>
        {parsed && (
          <span className={'nb-badge ' + (parsed.kind === 'unknown' ? 'bg-brand-err text-black' : 'bg-brand-info text-black')}>
            {parsed.kind === 'unknown' ? parsed.label : (KIND_LABEL[parsed.kind] || parsed.kind)}
          </span>
        )}
      </div>

      <label className="block text-[11px] text-muted mt-4">
        Target
        <input
          className="nb-input !py-1.5 text-sm mt-1 font-mono"
          value={target}
          onChange={(e) => onTarget(e.target.value)}
          placeholder="@username · t.me/channel/123 · t.me/+invite"
          disabled={disabled}
        />
      </label>
      <div className="text-[10px] text-muted mt-1">
        {parsed ? parsed.label : 'A profile, bot, channel, group, or a specific post link.'}
      </div>

      <label className="block text-[11px] text-muted mt-4">
        Report category
        <select
          className="nb-input !py-1.5 text-sm mt-1"
          value={reason}
          onChange={(e) => onReason(e.target.value)}
          disabled={disabled}
        >
          {REPORT_REASONS.map((item) => (
            <option key={item.value} value={item.value}>{item.label}</option>
          ))}
        </select>
      </label>
      <div className="text-[10px] text-muted mt-1">
        Fake and Scam both use Telegram&apos;s official “Fake account” reason — same as the mobile app.
      </div>

      <label className="block text-[11px] text-muted mt-4">
        Message variations / spintax
        <textarea
          className="nb-input !py-2 text-sm mt-1 font-mono"
          rows={5}
          value={messages}
          onChange={(e) => onMessages(e.target.value)}
          placeholder={'One variation per line, or spintax:\n{scam|fraud|stole my account}\n{please|kindly} review {this|it}'}
          disabled={disabled}
        />
      </label>
      <div className="flex items-center gap-2 mt-1 flex-wrap">
        <span className="text-[10px] text-muted">
          Each account gets a different line/spintax draw, so the exact text is never repeated.
        </span>
        <span className="nb-badge bg-white text-ink ml-auto">≈ {variations} variation(s)</span>
      </div>

      <ReportMessagePack onLoad={onMessages} disabled={disabled} />

      <label className="block text-[11px] text-muted mt-4">
        Optional proof / context note
        <input
          className="nb-input !py-1.5 text-sm mt-1"
          value={note}
          onChange={(e) => onNote(e.target.value)}
          placeholder="Short note for Scam or Other (e.g. took 120 USDT and blocked me)"
          maxLength={200}
          disabled={disabled}
        />
      </label>
      <div className="text-[10px] text-muted mt-1">
        Appended to every report message, trimmed to Telegram&apos;s 255-character limit.
      </div>
    </section>
  )
}
