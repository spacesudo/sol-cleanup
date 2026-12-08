import { useCallback, useEffect, useState } from 'react'
import type { Check, TokenXray } from './api'
import { getXray, peekXray } from './cache'
import Footer from './Footer'
import Nav from './Nav'
import { age, compactNum, compactUsd, pct, short } from './format'

const EXAMPLES = [
  { symbol: 'BONK', mint: 'DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263' },
  { symbol: 'JUP', mint: 'JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN' },
  { symbol: 'WIF', mint: 'EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm' },
  { symbol: 'PYUSD', mint: '2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo' },
]
const GROUPS = ['Contract', 'Holders', 'Market', 'Exit']
const DIST = [
  { key: 'top_10', label: 'Top 10', color: 'var(--violet)' },
  { key: '11_20', label: '11–20', color: 'var(--blue)' },
  { key: '21_40', label: '21–40', color: 'var(--teal)' },
  { key: 'rest', label: 'Everyone else', color: 'var(--gray)' },
]

const mintFromPath = () => decodeURIComponent(window.location.pathname.slice(3).replace(/\/$/, ''))
const tone = (score: number) => (score >= 80 ? 'good' : score >= 50 ? 'warn' : 'bad')

export default function XRay() {
  const [mint, setMint] = useState(mintFromPath)
  const [input, setInput] = useState(mint)
  const [xray, setXray] = useState<TokenXray | null>(() => (mint ? peekXray(mint) : null))
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)

  const open = useCallback((m: string) => {
    window.history.pushState(null, '', `/t/${m}`)
    setInput(m)
    setMint(m)
  }, [])

  useEffect(() => {
    const onPop = () => {
      setMint(mintFromPath())
      setInput(mintFromPath())
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    setError(null)
    setBusy(false)
    setCopied(false)
    if (!mint) return setXray(null)
    const hit = peekXray(mint)
    if (hit) return setXray(hit)
    let live = true
    setXray(null)
    setBusy(true)
    getXray(mint)
      .then((x) => live && setXray(x))
      .catch((e: Error) => live && setError(e.message))
      .finally(() => live && setBusy(false))
    return () => {
      live = false
    }
  }, [mint])

  return (
    <div className="page wide">
      <Nav active="xray" />

      <section className={xray ? 'hero compact' : 'hero'}>
        {!xray && (
          <>
            <span className="eyebrow"><i />Live Coingecko onchain data + Jupiter quotes</span>
            <h1>
              X-ray any <span className="grad">Solana token.</span>
            </h1>
            <p className="tagline">A 0–100 safety score covering contract risks, holder concentration, liquidity and the real cost of selling.</p>
          </>
        )}
        <form
          className="scan"
          onSubmit={(e) => {
            e.preventDefault()
            if (input.trim()) open(input.trim())
          }}
        >
          <svg className="scan-icon" viewBox="0 0 24 24" aria-hidden><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Paste a token mint address" spellCheck={false} />
          <button disabled={busy || !input.trim()}>X-ray</button>
        </form>
        {!xray && !busy && (
          <div className="chips">
            <span>Try</span>
            {EXAMPLES.map((e) => (
              <button key={e.mint} type="button" className="chip" onClick={() => open(e.mint)}>{e.symbol}</button>
            ))}
          </div>
        )}
        {busy && <p className="status"><span className="spinner" />Reading the contract, holders, pools and live exit quotes…</p>}
        {error && <p className="error">{error}</p>}
      </section>

      {xray && <Report x={xray} copied={copied} onCopy={() => navigator.clipboard.writeText(window.location.href).then(() => setCopied(true))} />}

      <Footer />
    </div>
  )
}

function Report({ x, copied, onCopy }: { x: TokenXray; copied: boolean; onCopy: () => void }) {
  const label = x.symbol || x.name || short(x.mint)
  const worst = x.checks.filter((c) => c.penalty).sort((a, b) => a.penalty - b.penalty)[0]
  const shareText = `${label} scores ${x.score}/100 on Token X-ray (${x.grade}).${worst?.detail ? ` ${worst.detail}` : ''} Data by @coingecko_api`
  return (
    <div className="xray">
      <section className="card head">
        <div className="who">
          <span className="icon lg">
            {label.slice(0, 1).toUpperCase()}
            {x.image_url && <img src={x.image_url} alt="" onError={(e) => e.currentTarget.remove()} />}
          </span>
          <div>
            <h2>
              {x.name || label} <span className="sym">{x.symbol}</span>
            </h2>
            <p className="mint">
              <a href={`https://solscan.io/token/${x.mint}`} target="_blank" rel="noreferrer">{short(x.mint)}</a>
              <span>·</span>
              <a href={`https://www.geckoterminal.com/solana/tokens/${x.mint}`} target="_blank" rel="noreferrer">GeckoTerminal ↗</a>
            </p>
            <p className="price">
              <Price v={x.price_usd} />
              {x.price_change_h24_pct != null && (
                <span className={`delta ${x.price_change_h24_pct >= 0 ? 'up' : 'down'}`}>{pct(x.price_change_h24_pct)} 24h</span>
              )}
            </p>
          </div>
        </div>
        <div className="verdict">
          <Ring score={x.score} />
          <div>
            <span className={`grade ${tone(x.score)}`}>{x.grade}</span>
            <p>{x.verdict}</p>
            <div className="actions">
              <a className="share" href={`https://x.com/intent/tweet?text=${encodeURIComponent(shareText)}&url=${encodeURIComponent(window.location.href)}`} target="_blank" rel="noreferrer">Share on X</a>
              <button className="ghost" onClick={onCopy}>{copied ? 'Copied' : 'Copy link'}</button>
            </div>
          </div>
        </div>
      </section>

      <section className="kpis">
        <Kpi label="Market cap" value={compactUsd(x.market_cap_usd ?? x.fdv_usd)} sub={x.market_cap_usd == null && x.fdv_usd != null ? 'FDV' : undefined} />
        <Kpi label="Liquidity" value={compactUsd(x.liquidity_usd)} sub={`${x.pools.length} pools`} />
        <Kpi label="24h volume" value={compactUsd(x.volume_h24_usd)} sub={`${compactNum(x.buys_h24 + x.sells_h24)} trades`} />
        <Kpi label="Holders" value={compactNum(x.holder_count)} sub={x.holders_change_30d_pct != null ? `${pct(x.holders_change_30d_pct)} in 30d` : undefined} spark={x.holders_chart.map((p) => p[1])} />
      </section>

      <div className="grid">
        <section className="card">
          <header><h3>Risk checks</h3><span className="muted">{x.checks.filter((c) => c.status === 'bad').length} critical · {x.checks.filter((c) => c.status === 'warn').length} warnings</span></header>
          {GROUPS.map((g) => {
            const rows = x.checks.filter((c) => c.group === g)
            if (!rows.length) return null
            return (
              <div key={g} className="checks">
                <span className="label">{g}</span>
                {rows.map((c) => <CheckRow key={c.label} c={c} />)}
              </div>
            )
          })}
        </section>

        <div className="stack">
          <section className="card">
            <header><h3>Exit cost</h3><span className="muted">Live Jupiter quotes to USDC</span></header>
            {x.exit.length ? (
              <>
                <div className="exits">
                  {x.exit.map((e) => (
                    <div key={e.size_usd} className="exit">
                      <span>Sell {compactUsd(e.size_usd)}</span>
                      <span className="track">
                        <span className={`fill ${e.loss_pct == null ? 'bad' : e.loss_pct > 10 ? 'bad' : e.loss_pct > 2 ? 'warn' : 'good'}`} style={{ width: `${e.loss_pct == null ? 100 : Math.max(2, Math.min(100, e.loss_pct))}%` }} />
                      </span>
                      <b className={e.loss_pct == null || e.loss_pct > 10 ? 'neg' : ''}>{e.loss_pct == null ? 'No route' : e.loss_pct < 0.05 ? '0%' : `-${e.loss_pct.toFixed(1)}%`}</b>
                    </div>
                  ))}
                </div>
                <p className="foot">
                  Largest sell under 2% loss: <b>{x.max_exit_usd ? compactUsd(x.max_exit_usd) : 'under $100'}</b>
                </p>
              </>
            ) : (
              <p className="muted">No price, so no exit quotes.</p>
            )}
          </section>

          {Object.keys(x.distribution).length > 0 && (
            <section className="card">
              <header><h3>Supply distribution</h3><span className="muted">Share of supply</span></header>
              <div className="dist">
                {DIST.map((d) => <span key={d.key} style={{ width: `${x.distribution[d.key] ?? 0}%`, background: d.color }} />)}
              </div>
              <div className="legend">
                {DIST.map((d) => (
                  <span key={d.key}><i style={{ background: d.color }} />{d.label}<b>{(x.distribution[d.key] ?? 0).toFixed(1)}%</b></span>
                ))}
              </div>
            </section>
          )}

          <section className="card">
            <header><h3>24h order flow</h3><span className="muted">{compactNum(x.buyers_h24)} buyers · {compactNum(x.sellers_h24)} sellers</span></header>
            <Flow buys={x.buys_h24} sells={x.sells_h24} />
          </section>
        </div>
      </div>

      <div className="grid even">
        {x.top_holders.length > 0 && (
          <section className="card">
            <header><h3>Top holders</h3></header>
            <div className="holders">
              {x.top_holders.map((h, i) => (
                <a key={h.address} className="holder" href={`https://solscan.io/account/${h.address}`} target="_blank" rel="noreferrer">
                  <span className="rank">{i + 1}</span>
                  <span className="addr">{short(h.address)}{h.label && <em>{h.label}</em>}</span>
                  <span className="bar"><span style={{ width: `${Math.min(100, h.pct * (100 / Math.max(...x.top_holders.map((t) => t.pct))))}%` }} /></span>
                  <b>{h.pct.toFixed(2)}%</b>
                </a>
              ))}
            </div>
          </section>
        )}
        {x.pools.length > 0 && (
          <section className="card">
            <header><h3>Pools</h3></header>
            <div className="pools">
              <div className="pool th"><span>Pool</span><span>Liquidity</span><span>24h vol</span><span>Age</span></div>
              {x.pools.map((p) => (
                <a key={p.address} className="pool" href={`https://www.geckoterminal.com/solana/pools/${p.address}`} target="_blank" rel="noreferrer">
                  <span>{p.name}<em>{p.dex?.replace(/[-_]/g, ' ')}</em></span>
                  <span>{compactUsd(p.reserve_usd)}</span>
                  <span>{compactUsd(p.volume_h24_usd)}</span>
                  <span>{age(p.created_at)}</span>
                </a>
              ))}
            </div>
          </section>
        )}
      </div>

      <section className="card banner">
        <div>
          <h3>Holding junk like this?</h3>
          <p className="muted">Scan your wallet, sell the dust and get the rent back from dead token accounts.</p>
        </div>
        <a className="cta" href="/">Clean up my wallet →</a>
      </section>
    </div>
  )
}

function Ring({ score }: { score: number }) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    const id = requestAnimationFrame(() => setShown(score))
    return () => cancelAnimationFrame(id)
  }, [score])
  const r = 52
  const c = 2 * Math.PI * r
  return (
    <div className={`ring ${tone(score)}`}>
      <svg viewBox="0 0 120 120">
        <circle cx="60" cy="60" r={r} className="track" />
        <circle cx="60" cy="60" r={r} className="arc" strokeDasharray={c} strokeDashoffset={c * (1 - shown / 100)} />
      </svg>
      <span><b>{score}</b>/100</span>
    </div>
  )
}

function CheckRow({ c }: { c: Check }) {
  const icon = { good: '✓', warn: '!', bad: '✕', unknown: '?' }[c.status]
  return (
    <div className={`check ${c.status}`}>
      <i>{icon}</i>
      <span className="what">
        {c.label}
        {c.detail && <small>{c.detail}</small>}
      </span>
      <b>{c.value}</b>
    </div>
  )
}

function Kpi({ label, value, sub, spark }: { label: string; value: string; sub?: string; spark?: number[] }) {
  return (
    <div className="card kpi">
      <span className="label">{label}</span>
      <b>{value}</b>
      {sub && <small>{sub}</small>}
      {spark && spark.length > 1 && <Spark points={spark} />}
    </div>
  )
}

function Spark({ points }: { points: number[] }) {
  const min = Math.min(...points)
  const span = Math.max(...points) - min || 1
  const xy = points.map((p, i) => `${(i / (points.length - 1)) * 100},${30 - ((p - min) / span) * 26}`)
  return (
    <svg className="spark" viewBox="0 0 100 32" preserveAspectRatio="none">
      <defs>
        <linearGradient id="sg" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="var(--violet)" stopOpacity="0.35" />
          <stop offset="1" stopColor="var(--violet)" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`M0,32 L${xy.join(' L')} L100,32 Z`} fill="url(#sg)" />
      <path d={`M${xy.join(' L')}`} fill="none" stroke="var(--violet)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

function Flow({ buys, sells }: { buys: number; sells: number }) {
  const total = buys + sells
  const b = total ? (buys / total) * 100 : 0
  return (
    <div className="flow">
      <div className={total ? 'flowbar' : 'flowbar none'}>
        {total > 0 && <span className="buy" style={{ width: `${b}%` }} />}
        {total > 0 && <span className="sell" style={{ width: `${100 - b}%` }} />}
      </div>
      <div className="flowlegend">
        <span><i className="buy" />Buys <b>{compactNum(buys)}</b></span>
        <span>Sells <b>{compactNum(sells)}</b><i className="sell" /></span>
      </div>
    </div>
  )
}

function Price({ v }: { v: number | null }) {
  if (v == null) return <span className="pv">—</span>
  if (v >= 0.01) return <span className="pv">${v.toLocaleString(undefined, { maximumFractionDigits: v >= 1 ? 2 : 4 })}</span>
  const m = v.toFixed(20).match(/^0\.(0+)(\d{1,4})/)
  if (!m) return <span className="pv">${v.toPrecision(3)}</span>
  return <span className="pv">$0.0<sub>{m[1].length}</sub>{m[2].replace(/0+$/, '')}</span>
}
