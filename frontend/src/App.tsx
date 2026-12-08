import { useCallback, useEffect, useMemo, useState } from 'react'
import { useConnection, useWallet } from '@solana/wallet-adapter-react'
import { buildCleanup, type Category, type TokenReport, type WalletReport } from './api'
import { forgetReport, getAutopsy, getReport, peekReport, prefetch } from './cache'
import { signAndSend } from './cleanup'
import Footer from './Footer'
import Nav from './Nav'
import { short, usd } from './format'

const LAMPORTS_PER_SOL = 1e9
const SECTIONS: { category: Category; title: string; blurb: string; defaultOn: boolean }[] = [
  { category: 'dead', title: 'Dead', blurb: 'No real market. Burned and closed to get the rent back.', defaultOn: true },
  { category: 'empty', title: 'Empty accounts', blurb: 'Zero balance, still holding rent. Closed.', defaultOn: true },
  { category: 'sellable', title: 'Sellable dust', blurb: 'Has liquidity. Sold to USDC, then closed.', defaultOn: true },
  { category: 'risky', title: 'Risky', blurb: 'Sellable, but with red flags. Sell it while you can.', defaultOn: true },
  { category: 'keep', title: 'Kept', blurb: 'Worth too much to call dust. Never touched.', defaultOn: false },
  { category: 'blocked', title: 'Blocked', blurb: "Can't be closed right now.", defaultOn: false },
]

const sol = (lamports: number) => `${(lamports / LAMPORTS_PER_SOL).toFixed(4)} SOL`

type Result = { usdc: number; rent: number; signatures: string[]; failed: number; skipped: string[] }

export default function App() {
  const { connection } = useConnection()
  const { publicKey, signAllTransactions } = useWallet()
  const [address, setAddress] = useState('')
  const [report, setReport] = useState<WalletReport | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [busy, setBusy] = useState(false)

  // Only the ?scan= link from Autopsy may reuse a prefetched report; explicit scans always hit the chain.
  const scan = useCallback(async (input: string, fresh = true) => {
    const owner = input.trim()
    if (fresh) forgetReport(owner)
    setError(null)
    setResult(null)
    const show = (r: WalletReport) => {
      setReport(r)
      const on = new Set(SECTIONS.filter((s) => s.defaultOn).map((s) => s.category))
      setSelected(new Set(r.tokens.filter((t) => on.has(t.category) && t.action !== 'none').map((t) => t.account.pubkey)))
      prefetch(getAutopsy(owner))
    }
    const hit = peekReport(owner)
    if (hit) return show(hit)
    setBusy(true)
    setStatus('Scanning wallet with Coingecko data…')
    try {
      show(await getReport(owner))
    } catch (e) {
      setReport(null)
      setSelected(new Set())
      setError((e as Error).message)
    } finally {
      setStatus(null)
      setBusy(false)
    }
  }, [])

  useEffect(() => {
    const owner = new URLSearchParams(window.location.search).get('scan')
    if (owner) {
      setAddress(owner)
      scan(owner, false)
    }
  }, [scan])

  useEffect(() => {
    if (publicKey) {
      setAddress(publicKey.toBase58())
      scan(publicKey.toBase58())
    }
  }, [publicKey, scan])

  const chosen = useMemo(() => report?.tokens.filter((t) => selected.has(t.account.pubkey)) ?? [], [report, selected])
  const rentFee = report?.summary.rent_fee_bps ?? 0
  const swapFee = report?.summary.swap_fee_bps ?? 0
  const afterFee = (v: number, bps: number) => v * (1 - bps / 10_000)
  const plannedRent = afterFee(chosen.reduce((n, t) => n + (t.action === 'swap' ? t.account.lamports : t.rent_lamports), 0), rentFee)
  const plannedUsd = afterFee(chosen.filter((t) => t.action === 'swap').reduce((n, t) => n + (t.market.value_usd ?? 0), 0), swapFee)
  const isOwner = !!publicKey && report?.owner === publicKey.toBase58()

  const toggle = (pk: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(pk)) next.delete(pk)
      else next.add(pk)
      return next
    })

  const runCleanup = async () => {
    if (!report || !publicKey || !signAllTransactions) return
    setBusy(true)
    setError(null)
    const owner = publicKey.toBase58()
    const res: Result = { usdc: 0, rent: 0, signatures: [], failed: 0, skipped: [] }
    try {
      setStatus('Building transactions (quotes checked against Coingecko prices)…')
      const plan = await buildCleanup(owner, [...selected])
      res.skipped = plan.skipped.map((s) => s.reason)
      setStatus(`Approve ${plan.swap_transactions.length + plan.close_transactions.length} transactions in your wallet…`)
      const sent = await signAndSend(connection, signAllTransactions, [...plan.swap_transactions, ...plan.close_transactions])
      const swapsOk = sent.slice(0, plan.swap_transactions.length).filter((s) => s.ok).length
      res.signatures.push(...sent.map((s) => s.signature))
      res.failed += sent.filter((s) => !s.ok).length
      res.usdc += plan.swap_transactions.length ? (plan.expected_usdc * swapsOk) / plan.swap_transactions.length : 0
      if (sent.slice(plan.swap_transactions.length).every((s) => s.ok)) res.rent += plan.rent_lamports

      if (plan.swap_accounts.length && swapsOk) {
        setStatus('Swaps done. Approve closing the emptied accounts…')
        const closePlan = await buildCleanup(owner, plan.swap_accounts)
        const closed = await signAndSend(connection, signAllTransactions, closePlan.close_transactions)
        res.signatures.push(...closed.map((s) => s.signature))
        res.failed += closed.filter((s) => !s.ok).length
        if (closed.every((s) => s.ok)) res.rent += closePlan.rent_lamports
      }
      setResult(res)
      await scan(owner)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setStatus(null)
      setBusy(false)
    }
  }

  const shareText = result
    ? `I just cleaned up my Solana wallet: recovered ${(result.rent / LAMPORTS_PER_SOL).toFixed(4)} SOL in rent and ~$${result.usdc.toFixed(2)} USDC from dust. Data by @coingecko_api`
    : ''

  const counts = report?.summary.counts
  return (
    <div className="page">
      <Nav active="cleanup" />

      <section className={report ? 'hero compact' : 'hero'}>
        {!report && (
          <>
            <span className="eyebrow"><i />Non-custodial · you sign every transaction</span>
            <h1>
              Clean up your <span className="grad">Solana wallet.</span>
            </h1>
            <p className="tagline">Find dead tokens, sell the dust, and get your rent back.</p>
          </>
        )}
        <form
          className="scan"
          onSubmit={(e) => {
            e.preventDefault()
            if (address.trim()) scan(address)
          }}
        >
<svg className="scan-icon" viewBox="0 0 24 24" aria-hidden><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <input
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="Paste a Solana address or connect a wallet"
            spellCheck={false}
          />
          <button disabled={busy || !address.trim()}>Scan</button>
        </form>
        {status && (
          <p className="status">
            <span className="spinner" />
            {status}
          </p>
        )}
        {error && <p className="error">{error}</p>}
      </section>

      {result && (
        <section className="result">
          <span className="label">Cleanup done</span>
          <p className="big">
            +{sol(result.rent)} <span>and ~${result.usdc.toFixed(2)} USDC</span>
          </p>
          {result.failed > 0 && <p className="error">{result.failed} transaction(s) didn't confirm. Rescan to retry.</p>}
          {result.skipped.filter((s) => s.includes('Jupiter')).map((s) => <p className="muted" key={s}>Skipped: {s}</p>)}
          <p className="links">
            {result.signatures.map((s) => (
              <a key={s} href={`https://solscan.io/tx/${s}`} target="_blank" rel="noreferrer">{short(s)}</a>
            ))}
          </p>
          <a className="share" href={`https://x.com/intent/tweet?text=${encodeURIComponent(shareText)}`} target="_blank" rel="noreferrer">
            Share on X
          </a>
        </section>
      )}

      {report && counts && (
        <>
          <section className="overview">
            <div>
              <span className="label">Recoverable</span>
              <p className="total">
                {sol(afterFee(report.summary.reclaimable_rent_lamports, rentFee))}
                <span> + {usd(afterFee(report.summary.sellable_value_usd, swapFee))} in dust</span>
              </p>
              <p className="muted">
                {report.summary.token_accounts} token accounts in {short(report.owner)}
                {report.summary.spent_on_dead_usd > 0 && ` · you paid ${usd(report.summary.spent_on_dead_usd)} for the dead ones`}
              </p>
              <a className="link" href={`/w/${report.owner}`}>See where the money went →</a>
              {(rentFee > 0 || swapFee > 0) && (
                <p className="muted">After a {rentFee / 100}% fee on recovered rent and {swapFee / 100}% on swaps.</p>
              )}
            </div>
            <div className="stats">
              {SECTIONS.map(({ category, title }) => (
                <div key={category} className={counts[category] ? 'stat' : 'stat zero'}>
                  <span className={`dot ${category}`} />
                  {title}
                  <b>{counts[category]}</b>
                </div>
              ))}
            </div>
          </section>

          {SECTIONS.map(({ category, title, blurb, defaultOn }) => {
            const rows = report.tokens.filter((t) => t.category === category)
            if (!rows.length) return null
            return (
              <details key={category} className="group" open={defaultOn}>
                <summary>
                  <span className={`dot ${category}`} />
                  <span className="title">{title}</span>
                  <span className="count">{rows.length}</span>
                  <span className="blurb">{blurb}</span>
                </summary>
                <div className="rows">
                  {rows.map((t) => (
                    <Row key={t.account.pubkey} t={t} checked={selected.has(t.account.pubkey)} onToggle={toggle} />
                  ))}
                </div>
              </details>
            )
          })}

          <div className="actionbar">
            <span>
              <b>{chosen.length}</b> selected <span className="muted">·</span> ≈ <b>{sol(plannedRent)}</b> + <b>{usd(plannedUsd)}</b>
            </span>
            {isOwner ? (
              <button disabled={busy || !chosen.length} onClick={runCleanup}>Clean up selected</button>
            ) : (
              <span className="muted">Connect this wallet to clean it up</span>
            )}
          </div>
        </>
      )}

      <Footer />
    </div>
  )
}

function Row({ t, checked, onToggle }: { t: TokenReport; checked: boolean; onToggle: (pk: string) => void }) {
  const disabled = t.action === 'none'
  const label = t.market.symbol || t.market.name || short(t.account.mint)
  const reasons = t.reasons.join(' ')
  const rent = t.action === 'swap' ? t.account.lamports : t.rent_lamports
  return (
    <label className={disabled ? 'row disabled' : 'row'}>
      <input type="checkbox" disabled={disabled} checked={checked && !disabled} onChange={() => onToggle(t.account.pubkey)} />
      <span className="icon">
        {label.slice(0, 1).toUpperCase()}
        {t.market.image_url && (
          <img src={t.market.image_url} alt="" loading="lazy" onError={(e) => e.currentTarget.remove()} />
        )}
      </span>
      <span className="token">
        <a href={`https://www.geckoterminal.com/solana/tokens/${t.account.mint}`} target="_blank" rel="noreferrer">
          {label}
        </a>
        <span className="reason" title={reasons}>{reasons}</span>
      </span>
      <span className="num">{usd(t.market.value_usd)}</span>
      <span className="num rent">{rent ? `+${sol(rent)}` : ''}</span>
    </label>
  )
}
