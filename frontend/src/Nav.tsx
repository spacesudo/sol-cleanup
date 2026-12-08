import { WalletMultiButton } from '@solana/wallet-adapter-react-ui'

type Tab = 'cleanup' | 'autopsy' | 'xray'
const TABS: { id: Tab; label: string; href: string }[] = [
  { id: 'cleanup', label: 'Cleanup', href: '/' },
  { id: 'autopsy', label: 'Autopsy', href: '/w/' },
  { id: 'xray', label: 'X-ray', href: '/t/' },
]

export function Logo() {
  return (
    <svg className="logo" viewBox="0 0 32 32" aria-hidden>
      <defs>
        <linearGradient id="lg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#b69cff" />
          <stop offset="1" stopColor="#3ee6b4" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#lg)" />
      <path d="M10 20.5c1.6 1.4 3.6 2 6 2 3 0 5-1.3 5-3.4 0-4.6-10.4-2.4-10.4-7 0-2 2-3.6 5-3.6 2.2 0 4 .6 5.4 1.8" fill="none" stroke="#0b0b10" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  )
}

export default function Nav({ active }: { active: Tab }) {
  return (
    <header className="nav">
      <a className="brand" href="/">
        <Logo />
        <span>Sol Cleanup</span>
      </a>
      <nav className="tabs">
        {TABS.map((t) => (
          <a key={t.id} className={active === t.id ? 'on' : ''} href={t.href}>{t.label}</a>
        ))}
      </nav>
      <WalletMultiButton />
    </header>
  )
}
