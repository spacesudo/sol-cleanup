import { WalletMultiButton } from '@solana/wallet-adapter-react-ui'

export default function Nav({ active }: { active: 'cleanup' | 'autopsy' }) {
  return (
    <header className="nav">
      <a className="brand" href="/">
        <span className="logo" />
        Sol Cleanup
      </a>
      <nav className="tabs">
        <a className={active === 'cleanup' ? 'on' : ''} href="/">Cleanup</a>
        <a className={active === 'autopsy' ? 'on' : ''} href="/w/">Autopsy</a>
      </nav>
      <WalletMultiButton />
    </header>
  )
}
