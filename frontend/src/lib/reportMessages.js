// Ready-to-use report text packs. Each pack has 25 unique variations so a
// 20-account batch never sends the same wording twice. {placeholders} are
// filled from the facts form in the Report tab.

export const MESSAGE_PACK_TYPES = [
  { value: 'bot', label: 'Bot' },
  { value: 'channel', label: 'Channel' },
  { value: 'personal', label: 'Personal' },
]

export const MESSAGE_PACKS = {
  bot: [
    'I deposited funds into this wallet bot and requested a {amount} withdrawal on {date}. The balance was deducted but the payout never arrived, and support {support} stopped responding. Please review this bot\u2019s withdrawal flow.',
    'This bot shows a completed withdrawal but no transaction was sent. My {amount} payout from {date} is still missing; reference: {txid}.',
    'The bot keeps asking for a new deposit or fee before releasing my {amount} withdrawal. That is an advance-fee pattern. Please check {bot}.',
    'I have used {bot} since {date}; my withdrawal of {amount} is stuck and the bot\u2019s support account {support} no longer replies.',
    'After my {amount} withdrawal request, the bot balance updated but no on-chain transaction appeared. Support closed the chat without a solution.',
    'This wallet bot advertises instant withdrawals, but mine has been pending since {date}. No tx hash, no support reply, no refund.',
    'I am reporting {bot} for withholding a {amount} withdrawal. The bot took the fee and then stopped processing my account.',
    'The bot\u2019s withdrawal button no longer works after I requested {amount} on {date}. Support {support} read the message and went silent.',
    'My deposit was accepted; my withdrawal was not. The {amount} balance is visible in the bot but cannot be withdrawn. Please review.',
    'The bot promised to process my {amount} withdrawal within 24 hours on {date}. It has been longer and no payment or txid exists.',
    'I was asked to pay an extra \u201cverification\u201d fee to unlock my {amount} withdrawal. After paying, the bot stopped responding.',
    'This bot is still posting withdrawal ads while my {amount} payout is frozen. Support {support} is ignoring the case.',
    'The bot\u2019s transaction history shows my {amount} withdrawal as \u201cprocessing\u201d since {date}, but no blockchain transaction exists.',
    'I contacted {bot} support through {support}; they promised a refund, then blocked me. My {amount} is still unpaid.',
    'The bot accepted my deposit and showed a balance, but the withdrawal request has been silently cancelled twice.',
    'My {amount} withdrawal from {date} was never sent. The bot now replies with generic messages and no tx hash.',
    'I am reporting a repeated pattern: {bot} collects deposits, delays withdrawals, and asks for more fees. My case is {amount} from {date}.',
    'The bot says my withdrawal was \u201csent successfully\u201d but the wallet received nothing. Reference: {txid}. Please verify.',
    'I have screenshots of the {amount} balance, the withdrawal request, and the empty transaction history. Support {support} stopped replying.',
    'The bot\u2019s terms say instant payout; my {amount} withdrawal has been pending for days. No support ticket, no refund.',
    'After I requested {amount}, the bot changed its minimum withdrawal rules and refused to release the existing balance.',
    'The bot is still active and accepting new deposits while my {amount} withdrawal from {date} is unresolved.',
    'I was told to wait 24h, then 48h, then 7 days. The {amount} payout never arrived and support {support} is now silent.',
    'This is not a network delay: the bot has no outgoing transaction for my withdrawal. Please review {bot} and its linked support.',
    'I am reporting {bot} for a missing {amount} withdrawal and misleading payout promises. I can provide chat logs and the request ID.',
  ],

  channel: [
    'This channel\u2019s pinned \u201cHow to Withdraw\u201d post points users to {bot}, but my {amount} withdrawal from {date} was never paid. The instructions are misleading.',
    'The channel keeps posting withdrawal proofs and price updates while users\u2019 payouts are stuck. My {amount} withdrawal is still missing.',
    'I followed the withdrawal guide posted here and deposited funds. The {amount} payout never arrived; support {support} stopped responding.',
    'This channel promotes {bot} as a safe wallet. My experience on {date} was a missing {amount} withdrawal and no support.',
    'The channel\u2019s \u201cSell account\u201d and withdrawal posts attract users to a service that is not paying. Please review the channel and its linked bot.',
    'The pinned post says withdrawals are easy, but my {amount} request has been pending since {date}. No tx hash, no refund.',
    'The channel is used to advertise {bot}; users are then asked for extra fees to release withdrawals. My {amount} is still unpaid.',
    'I joined through this channel, followed the withdrawal steps, and lost my {amount}. Support {support} went silent.',
    'This channel continues to publish payout screenshots while my {amount} withdrawal is frozen. Please check the claims.',
    'The channel\u2019s withdrawal tutorial does not mention the hidden fees or the stalled payouts. My {amount} from {date} is missing.',
    'I am reporting this channel for promoting a wallet bot that withholds withdrawals. My case: {amount}, {date}, reference {txid}.',
    'The channel advertises \u201cinstant withdrawal\u201d but my request has been stuck for days. Support {support} does not answer.',
    'Users in the comments report the same problem: deposits accepted, withdrawals delayed. My {amount} is one of them.',
    'The channel\u2019s December price and withdrawal update still promotes the service while my {amount} payout is unresolved.',
    'I followed the pinned withdrawal post exactly; the bot took my deposit and never paid the {amount} withdrawal.',
    'This channel is the public face of {bot}. It should be reviewed together with the bot and support {support}.',
    'The channel posts payout proof and account-sale lists. My own {amount} withdrawal from {date} never arrived.',
    'The withdrawal instructions here led me to a bot that asks for more fees. I paid once; the {amount} payout never came.',
    'The channel says support is available, but {support} stopped replying after I sent my {amount} withdrawal details.',
    'I am reporting the channel\u2019s misleading withdrawal promotion. The linked bot has not sent my {amount} from {date}.',
    'The channel keeps deleting critical comments while leaving withdrawal ads up. My {amount} is still missing.',
    'This is a public warning: the withdrawal method promoted here did not pay my {amount}. Reference: {txid}.',
    'The channel\u2019s \u201cofficial\u201d status makes users trust {bot}. My {amount} withdrawal is proof that the process is not reliable.',
    'I used the channel\u2019s referral and withdrawal link, deposited, and never received the {amount} payout. Support {support} is silent.',
    'Please review this channel\u2019s withdrawal claims and its connection to {bot}. My {amount} withdrawal from {date} is still unpaid.',
  ],

  personal: [
    'I contacted this support account about my {amount} withdrawal from {bot}. They promised to check, then stopped replying and blocked me.',
    'This account handled my case on {date}: I sent the transaction details, they went silent, and my {amount} payout is still unpaid.',
    'I was told by {support} that the withdrawal would be processed. It was not, and the account stopped answering my messages.',
    'This support account asked me to pay an extra fee to release my {amount} withdrawal, then ignored me after payment.',
    'I have the chat where {support} confirms my {amount} withdrawal request and later blocks me. Please review this account.',
    'After I reported the missing {amount}, this account deleted the conversation and stopped responding.',
    'I contacted {support} on {date}; they promised a refund but never sent it. The {amount} withdrawal is still missing.',
    'This account is advertised as support for {bot}, but it only delays and then blocks users with unpaid withdrawals.',
    'I sent proof of deposit and the {amount} withdrawal request. {support} read it and never replied.',
    'The account told me to wait 24 hours three times. The {amount} payout never arrived and now the account is silent.',
    'I am reporting {support} for handling a {amount} withdrawal case and then disappearing without a transaction.',
    'This support account asked for my wallet address and txid, then stopped responding. My {amount} is still unpaid.',
    'I was blocked by {support} immediately after asking for the {amount} withdrawal status.',
    'The account claims to help with withdrawals but only sends copied replies. My case from {date} is unresolved.',
    'I have screenshots of {support} promising the {amount} payout and then ignoring every follow-up.',
    'This account is the support contact listed by {bot}. It should be reviewed for the missing {amount} withdrawal.',
    'After I mentioned reporting the scam, {support} blocked me. The {amount} withdrawal is still not paid.',
    'I contacted {support} with the txid {txid}; they said it was a network issue, then never replied again.',
    'The account told me to pay a gas fee for my {amount} withdrawal. After payment, no payout and no response.',
    'This is a support account that collects withdrawal details and then goes silent. My {amount} from {date} is missing.',
    'I asked {support} for a simple transaction hash; they blocked me instead of answering.',
    'The account promised a refund on {date} and did not send it. I am still waiting for {amount}.',
    'I am reporting {support} for misleading withdrawal support and ignoring a {amount} payout request.',
    'The chat shows {support} confirming my request, then deleting messages and blocking me. Please review.',
    'I have proof of the {amount} withdrawal request and the conversation with {support}. The payout was never sent.',
  ],
}

export function renderMessagePack(packKey, facts = {}) {
  const pack = MESSAGE_PACKS[packKey] || []
  const today = new Date().toLocaleDateString('en-GB', {
    day: '2-digit', month: 'short', year: 'numeric',
  })
  const values = {
    amount: (facts.amount || '').trim() || '10 USDT',
    date: (facts.date || '').trim() || today,
    txid: (facts.txid || '').trim() || 'not provided',
    bot: (facts.bot || '').trim() || '@BGT_Wallet_bot',
    channel: (facts.channel || '').trim() || '@BGTUpdate',
    support: (facts.support || '').trim() || '@FunderBGT',
  }
  return pack
    .map((line) => line.replace(/\{(\w+)\}/g, (_, key) => values[key] ?? `{${key}}`))
    .join('\n')
}
