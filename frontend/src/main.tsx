import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ConnectionProvider, WalletProvider } from '@solana/wallet-adapter-react'
import { WalletModalProvider } from '@solana/wallet-adapter-react-ui'
import '@solana/wallet-adapter-react-ui/styles.css'
import './index.css'
import App from './App.tsx'
import Autopsy from './Autopsy.tsx'
import XRay from './XRay.tsx'

// Same-origin proxy: public RPCs reject sendTransaction from browsers.
const RPC_URL = import.meta.env.VITE_SOLANA_RPC_URL || `${window.location.origin}/api/rpc`

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConnectionProvider endpoint={RPC_URL}>
      <WalletProvider wallets={[]} autoConnect>
        <WalletModalProvider>
          {window.location.pathname.startsWith('/w/') ? <Autopsy /> : window.location.pathname.startsWith('/t/') ? <XRay /> : <App />}
        </WalletModalProvider>
      </WalletProvider>
    </ConnectionProvider>
  </StrictMode>,
)
