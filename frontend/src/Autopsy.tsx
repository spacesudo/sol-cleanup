import { useCallback, useEffect, useState } from 'react'
import { useWallet } from '@solana/wallet-adapter-react'
import { type Cause, type TokenAutopsy, type WalletAutopsy } from './api'
import { getAutopsy, getReport, peekAutopsy, prefetch } from './cache'
import Footer from './Footer'
import Nav from './Nav'
import { ago, short, signedUsd, usd } from './format'

const CAUSES: Record<Cause, string> = {
  rugged: 'Rugged',
  abandoned: 'Abandoned',
  dumped: 'Dumped',
  sold_at_loss: 'Sold at a loss',
  underwater: 'Underwater',
  win: 'Win',
}

const ownerFromPath = () => decodeURIComponent(window.location.pathname.slice(3).replace(/\/$/, ''))

export default function Autopsy() {
  const { publicKey } = useWallet()
  const [owner, setOwner] = useState(ownerFromPath)
  const [address, setAddress] = useState(owner)
  const [autopsy, setAutopsy] = useState<WalletAutopsy | null>(() => owner ? peekAutopsy(owner) : null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)

  const open = useCallback((addr: string) => {
    window.history.pushState(null, '', `/w/${addr}`)
    setAddress(addr)
    setOwner(addr)
  }, [])

  useEffect(() => {
    const onPop = () => {
      setOwner(ownerFromPath())
      setAddress(ownerFromPath())
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    if (!owner && publicKey) open(publicKey.toBase58())
  }, [owner, publicKey, open])

  useEffect(() => {
    setError(null)
    setBusy(false)
    if (!owner) return setAutopsy(null)
    const show = (a: WalletAutopsy) => {
      setAutopsy(a)
      prefetch(getReport(owner))
    }
    const hit = peekAutopsy(owner)
    if (hit) return show(hit)
    let live = true
    setAutopsy(null)
    setBusy(true)
    getAutopsy(owner)
      .then((a) => live && show(a))
      .catch((e: Error) => live && setError(e.message))
      .finally(() => live && setBusy(false))
    return () => {
      live = false
    }
  }, [owner])

  const s = autopsy?.summary
  const total = s ? s.realized_pnl_usd + s.unrealized_pnl_usd : 0
  const link = `${window.location.origin}/w/${owner}`
  const shareText = s
    ? s.dead
      ? `My Solana wallet autopsy: ${s.dead} dead tokens cost me ${usd(s.lost_to_dead_usd)}. Data by @coingecko_api`
      : `My Solana wallet autopsy: ${s.losers} of ${s.tokens_traded} tokens lost money. Data by @coingecko_api`
    : ''

  return (
    <div className="page wide">
      <Nav active="autopsy" />

      <section className={autopsy ? 'hero compact' : 'hero'}>
        {!autopsy && (
          <>
            <span className="eyebrow"><i />Wallet PnL from Coingecko onchain data</span>
            <h1>
              Where did the <span className="grad">money go?</span>
            </h1>
            <p className="tagline">A loss-by-loss autopsy of any Solana wallet: rugs, dead tokens and red flags.</p>
          </>
        )}
        <form
          className="scan"
          onSubmit={(e) => {
            e.preventDefault()
            if (address.trim()) open(address.trim())
          }}
        >
<svg className="scan-icon" viewBox="0 0 24 24" aria-hidden><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <input
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="Paste a Solana address or connect a wallet"
            spellCheck={false}
          />
          <button disabled={busy || !address.trim()}>Analyze</button>
        </form>
        {busy && (
          <p className="status">
            <span className="spinner" />
            Pulling trade history and pool data from Coingecko…
          </p>
        )}
        {error && <p className="error">{error}</p>}
      </section>

      {autopsy && s && (
        <>
          <section className="overview">
            <div>
              <span className="label">Total PnL · {short(autopsy.owner)}</span>
              <p className={total < 0 ? 'total neg' : 'total pos'}>{signedUsd(total)}</p>
              <p className="muted">
                {signedUsd(s.realized_pnl_usd)} realized · {signedUsd(s.unrealized_pnl_usd)} unrealized · {s.tokens_traded} tokens
                traded
              </p>
            </div>
            <div className="stats">
              <div className="stat"><span className="dot sellable" />Winners<b>{s.winners}</b></div>
              <div className="stat"><span className="dot risky" />Losers<b>{s.losers}</b></div>
              <div className="stat"><span className="dot dead" />Dead<b>{s.dead}</b></div>
            </div>
          </section>

          {autopsy.balance && (
            <section className="kpis three">
              <div className="card kpi">
                <span className="label">Wallet balance</span>
                <b>{usd(autopsy.balance.total_usd)}</b>
                <small>SOL and tokens, priced now</small>
              </div>
              <div className="card kpi">
                <span className="label">SOL</span>
                <b>{autopsy.balance.sol.toLocaleString(undefined, { maximumFractionDigits: 4 })} SOL</b>
                <small>{usd(autopsy.balance.sol_usd)}</small>
              </div>
              <div className="card kpi">
                <span className="label">Tokens</span>
                <b>{usd(autopsy.balance.tokens_usd)}</b>
                <small>{autopsy.balance.token_count} tokens held</small>
              </div>
            </section>
          )}

          <section className="callout">
            <p>
              {s.dead ? (
                <><b>{s.dead} dead token{s.dead === 1 ? '' : 's'}</b> cost you <b>{usd(s.lost_to_dead_usd)}</b>.</>
              ) : (
                <>No rugs or dead tokens among your biggest losses.</>
              )}
            </p>
            <div className="actions">
              <a className="share" href={`https://x.com/intent/tweet?text=${encodeURIComponent(shareText)}&url=${encodeURIComponent(link)}`} target="_blank" rel="noreferrer">
                Share on X
              </a>
              <button
                className="ghost"
                onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true))}
              >
                {copied ? 'Copied' : 'Copy link'}
              </button>
              <a className="cta" href={`/?scan=${autopsy.owner}`}>Clean up the dead ones →</a>
            </div>
          </section>

          <div className="grid even">
          <section className="losses">
            <span className="label">Biggest losses</span>
            {autopsy.tokens.length ? (
              autopsy.tokens.map((t) => <Loss key={t.mint} t={t} />)
            ) : (
              <p className="muted pad">No losing tokens found.</p>
            )}
          </section>

          <section className="losses">
            <span className="label">Biggest wins</span>
            {autopsy.wins.length ? (
              autopsy.wins.map((t) => <Loss key={t.mint} t={t} />)
            ) : (
              <p className="muted pad">No winning tokens found.</p>
            )}
          </section>
          </div>

          {autopsy.transactions.length > 0 && (
            <section className="losses">
              <span className="label">Recent transactions</span>
              {autopsy.transactions.map((tx) => (
                <a key={tx.signature} className="tx" href={`https://solscan.io/tx/${tx.signature}`} target="_blank" rel="noreferrer">
                  <span className={tx.ok ? 'dot sellable' : 'dot dead'} />
                  <span className="sig">{tx.signature.slice(0, 20)}…{tx.signature.slice(-8)}</span>
                  <span className="sub">{tx.ok ? '' : 'Failed · '}{tx.block_time ? ago(tx.block_time) : ''}</span>
                  <span className="sub">Solscan ↗</span>
                </a>
              ))}
              <a className="tx more" href={`https://solscan.io/account/${autopsy.owner}`} target="_blank" rel="noreferrer">
                All transactions on Solscan ↗
              </a>
            </section>
          )}
        </>
      )}

      <Footer />
    </div>
  )
}

function Loss({ t }: { t: TokenAutopsy }) {
  const label = t.symbol || t.name || short(t.mint)
  return (
    <div className="loss">
      <span className="icon">{label.slice(0, 1).toUpperCase()}</span>
      <span className="token">
        <span className="line">
          <a href={`https://www.geckoterminal.com/solana/tokens/${t.mint}`} target="_blank" rel="noreferrer">{label}</a>
          <span className={`badge ${t.cause}`}>{CAUSES[t.cause]}</span>
        </span>
        <span className="reason">{t.verdict}</span>
        {t.red_flags.length > 0 && (
          <span className="flags">
            {t.red_flags.map((f) => <span key={f}>{f}</span>)}
          </span>
        )}
      </span>
      <span className="num">
        <span className={t.pnl_usd < 0 ? 'neg' : 'pos'}>{signedUsd(t.pnl_usd)}</span>
        <span className="sub">{t.spent_usd ? `spent ${usd(t.spent_usd)}` : 'airdrop'}</span>
      </span>
    </div>
  )
}
