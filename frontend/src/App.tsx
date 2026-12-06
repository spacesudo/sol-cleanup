import { useCallback, useEffect, useMemo, useState } from 'react'
import { useConnection, useWallet } from '@solana/wallet-adapter-react'
import { WalletMultiButton } from '@solana/wallet-adapter-react-ui'
import { buildCleanup, fetchReport, type Category, type TokenReport, type WalletReport } from './api'
import { signAndSend } from './cleanup'

const LAMPORTS_PER_SOL = 1e9
const SECTIONS: { category: Category; title: string; blurb: string; defaultOn: boolean }[] = [
  { category: 'dead', title: 'Dead', blurb: 'No real market. Burned and closed to get the rent back.', defaultOn: true },
  { category: 'empty', title: 'Empty accounts', blurb: 'Zero balance, still holding rent. Closed.', defaultOn: true },
  { category: 'sellable', title: 'Sellable dust', blurb: 'Has liquidity. Sold to USDC, then closed.', defaultOn: true },
  { category: 'risky', title: 'Risky', blurb: 'Sellable, but with red flags. Sell it while you can.', defaultOn: true },
  { category: 'keep', title: 'Kept', blurb: 'Worth too much to call dust. Never touched.', defaultOn: false },
  { category: 'blocked', title: 'Blocked', blurb: "Can't be closed right now.", defaultOn: false },
]

const usd = (v: number | null | undefined) =>
  v == null ? '—' : v >= 1 ? `$${v.toLocaleString(undefined, { maximumFractionDigits: 2 })}` : `$${v.toPrecision(2)}`
const sol = (lamports: number) => `${(lamports / LAMPORTS_PER_SOL).toFixed(4)} SOL`
const short = (s: string) => `${s.slice(0, 4)}…${s.slice(-4)}`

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

  const scan = useCallback(async (owner: string) => {
    setBusy(true)
    setError(null)
    setResult(null)
    setStatus('Scanning wallet with Coingecko data…')
    try {
      const r = await fetchReport(owner.trim())
      setReport(r)
      const on = new Set(SECTIONS.filter((s) => s.defaultOn).map((s) => s.category))
      setSelected(new Set(r.tokens.filter((t) => on.has(t.category) && t.action !== 'none').map((t) => t.account.pubkey)))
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
    if (publicKey) {
      setAddress(publicKey.toBase58())
      scan(publicKey.toBase58())
    }
  }, [publicKey, scan])

  const chosen = useMemo(() => report?.tokens.filter((t) => selected.has(t.account.pubkey)) ?? [], [report, selected])
  const plannedRent = chosen.reduce((n, t) => n + (t.action === 'swap' ? t.account.lamports : t.rent_lamports), 0)
  const plannedUsd = chosen.filter((t) => t.action === 'swap').reduce((n, t) => n + (t.market.value_usd ?? 0), 0)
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

  return (
    <div className="page">
      <header>
        <div>
          <h1>Sol Cleanup</h1>
          <p className="tagline">Find the dead tokens in your Solana wallet, sell the dust, and get your rent back.</p>
        </div>
        <WalletMultiButton />
      </header>

      <form
        className="scan"
        onSubmit={(e) => {
          e.preventDefault()
          if (address.trim()) scan(address)
        }}
      >
        <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Connect a wallet or paste any Solana address" />
        <button disabled={busy || !address.trim()}>Scan</button>
      </form>

      {status && <p className="status">{status}</p>}
      {error && <p className="error">{error}</p>}

      {result && (
        <section className="result">
          <h2>Cleanup done</h2>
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

      {report && (
        <>
          <section className="cards">
            <div className="card">
              <span>Rent you can reclaim</span>
              <strong>{sol(report.summary.reclaimable_rent_lamports)}</strong>
            </div>
            <div className="card">
              <span>Dust you can sell</span>
              <strong>{usd(report.summary.sellable_value_usd)}</strong>
            </div>
            <div className="card">
              <span>Dead tokens</span>
              <strong>{report.summary.counts.dead}</strong>
              {report.summary.spent_on_dead_usd > 0 && <em>you paid {usd(report.summary.spent_on_dead_usd)} for them</em>}
            </div>
            <div className="card">
              <span>Token accounts</span>
              <strong>{report.summary.token_accounts}</strong>
            </div>
          </section>

          <div className="actionbar">
            <span>
              Selected {chosen.length}: about <b>{sol(plannedRent)}</b> + <b>{usd(plannedUsd)}</b>
            </span>
            {isOwner ? (
              <button disabled={busy || !chosen.length} onClick={runCleanup}>Clean up selected</button>
            ) : (
              <span className="muted">Connect this wallet to clean it up.</span>
            )}
          </div>

          {SECTIONS.map(({ category, title, blurb }) => {
            const rows = report.tokens.filter((t) => t.category === category)
            if (!rows.length) return null
            return (
              <section key={category} className={`group ${category}`}>
                <h2>
                  {title} <span className="count">{rows.length}</span>
                </h2>
                <p className="muted">{blurb}</p>
                <table>
                  <tbody>
                    {rows.map((t) => (
                      <Row key={t.account.pubkey} t={t} checked={selected.has(t.account.pubkey)} onToggle={toggle} />
                    ))}
                  </tbody>
                </table>
              </section>
            )
          })}
        </>
      )}

      <footer>
        <a href="https://www.coingecko.com/en/api" target="_blank" rel="noreferrer">
          Market, security and liquidity data by CoinGecko
        </a>
        <span> · Swaps by Jupiter</span>
      </footer>
    </div>
  )
}

function Row({ t, checked, onToggle }: { t: TokenReport; checked: boolean; onToggle: (pk: string) => void }) {
  const disabled = t.action === 'none'
  const label = t.market.symbol || t.market.name || short(t.account.mint)
  return (
    <tr className={disabled ? 'disabled' : ''}>
      <td className="check">
        <input type="checkbox" disabled={disabled} checked={checked && !disabled} onChange={() => onToggle(t.account.pubkey)} />
      </td>
      <td>
        <a href={`https://www.geckoterminal.com/solana/tokens/${t.account.mint}`} target="_blank" rel="noreferrer">
          <b>{label}</b>
        </a>
        <div className="reasons">{t.reasons.join(' ')}</div>
      </td>
      <td className="num">{usd(t.market.value_usd)}</td>
      <td className="num muted">{t.rent_lamports ? `+${sol(t.rent_lamports)}` : ''}</td>
    </tr>
  )
}
