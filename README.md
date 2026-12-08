# Sol Cleanup

Find the dead tokens in your Solana wallet, sell the dust, and get your rent back.

Every Solana token account locks about 0.002 SOL of rent. Most wallets carry dozens of accounts for airdropped scams, rugged memecoins and dust worth less than the fee to sell. Sol Cleanup scans a wallet, uses Coingecko onchain data to sort every token, and builds the transactions to clean it up. You review the list and sign in your own wallet. Nothing is ever signed server-side.

| Category | Meaning | Action |
|---|---|---|
| Dead | No price, under $1,000 of liquidity, honeypot, or worth less than a swap fee | Burn the balance and close the account |
| Empty | Zero balance (or wrapped SOL) | Close the account |
| Sellable | Has real liquidity | Swap to USDC via Jupiter, then close |
| Risky | Sellable, but mint/freeze authority is live or the top 10 holders own over 70% | Same as sellable, with the warnings shown |
| Kept | Worth $25 or more, or USDC | Never touched |
| Blocked | Frozen by the issuer, or holding withheld Token-2022 fees | Can't be closed |

## How Coingecko API is used

All market, security and liquidity data comes from the Coingecko onchain API (Solana network `solana`):

| Endpoint | Used for |
|---|---|
| `GET /onchain/wallets/{address}/balances` | Price, holding value and total liquidity for every token in the wallet |
| `GET /onchain/networks/solana/tokens/{address}/info` | Mint/freeze authority, honeypot flag, GT score, top-10 holder share |
| `GET /onchain/networks/solana/tokens/{address}/pools` | Pool count, liquidity and 24h volume, to separate sellable from dead |
| `GET /onchain/simple/networks/solana/token_price/{addresses}` | Fallback prices for tokens missing from the balances response |
| `GET /onchain/wallets/{address}/pnl` | What the user paid for tokens that are now dead |

Before any swap, the Jupiter quote is compared with the Coingecko price. If the quote is more than 5% worse, the swap is skipped and the reason is shown. Token info and pool responses are cached (Redis or in-memory, 15 minutes) so rescans cost almost no API calls. Data is attributed to CoinGecko in the UI.

## How Solana is used

- Token accounts (SPL Token and Token-2022) are read from a Solana RPC node with `getTokenAccountsByOwner`.
- The backend builds unsigned transactions: `BurnChecked` + `CloseAccount` for dead tokens, `CloseAccount` for empty ones, packed into as few transactions as fit Solana's 1,232-byte limit. Rent goes back to the owner.
- Sellable tokens are swapped to USDC with Jupiter swap transactions. After the swaps confirm, the emptied accounts are closed in a second step.
- The user connects any Wallet Standard wallet (Phantom, Solflare, Backpack) and signs everything with `signAllTransactions`.

## Run it

Requirements: Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
git clone https://github.com/spacesudo/sol-cleanup && cd sol-cleanup
cp .env.example backend/.env   # add your COINGECKO_API_KEY

# build the UI once; the backend serves it
cd frontend && npm install && npm run build && cd ..

cd backend && uv sync && uv run uvicorn sol_cleanup.main:app --port 8000
```

Open http://localhost:8000. Paste any Solana address to see its report, or connect your wallet to clean it up.

For frontend development, run `npm run dev` in `frontend/` (port 5173, proxies `/api` to port 8000).

### Tests

```bash
cd backend && uv run pytest && uv run ruff check .
```

## Deploy to Vercel

Live: https://sol-cleanup.vercel.app

`vercel.json` builds `frontend/` as static files and serves FastAPI from `api/index.py` as a Python function (dependencies in `requirements.txt`); `/api/*` is rewritten to it.

```bash
vercel link
vercel env add COINGECKO_API_KEY production
vercel deploy --prod
```

## Wallet Autopsy

`/w/{address}` explains where a wallet's money went. It uses Coingecko's wallet PnL for totals, then takes the worst `AUTOPSY_MAX_TOKENS` (default 20) losing tokens and tags each one using token info, top pools and daily OHLCV:

| Cause | Rule |
| --- | --- |
| Sold at a loss | Nothing left to hold; sold below the average buy |
| Rugged | No pools, or under `MIN_LIQUIDITY_USD` of liquidity |
| Abandoned | Under `AUTOPSY_MIN_VOLUME_USD` ($100) of 24h volume |
| Dumped | Price `AUTOPSY_DUMPED_PCT` (80%) or more below its peak |
| Underwater | Still trading, below the average buy |

Red flags (mint/freeze authority, honeypot, top-10 concentration, low GeckoTerminal score) are what Coingecko reports today, since the PnL endpoint has no buy dates. SOL and stablecoins are left out of the token list. `/api/og/{address}.png` renders the share card, and `/w/{address}` adds Open Graph tags so links unfurl on X.

## Token X-ray

`/t/{mint}` scores any Solana token from 0 to 100. Each check has a penalty; the score is 100 plus the penalties, and the verdict is the three worst findings in plain English.

| Group | Checks | Source |
| --- | --- | --- |
| Contract | Honeypot, mint and freeze authority, Token-2022 permanent delegate, transfer fee, transfer hook, frozen default state, non-transferable | Mint account over RPC, Coingecko token info |
| Holders | Top-10 share, developer share, holder count, 30-day holder change | Coingecko token info, `top_holders`, `holders_chart` |
| Market | Liquidity, 24h volume, main pool age, distance from peak, GeckoTerminal score | Coingecko pools and OHLCV |
| Exit | Slippage selling $100, $1k, $10k and $100k into USDC; largest sell under 2% loss | Live Jupiter quotes |

`/api/og/t/{mint}.png` renders the share card, and `/t/{mint}` embeds the X-ray and Open Graph tags in the page.

## Fees

Off by default. Set `FEE_WALLET` (a wallet that already holds SOL; transfers smaller than Solana's rent minimum to an unfunded address fail) to charge `RENT_FEE_BPS` (default 15%) of recovered rent, as a SOL transfer at the end of each close transaction, and `SWAP_FEE_BPS` (default 0.5%) on swaps via Jupiter's `platformFeeBps`. Swap fees are paid in USDC to the fee wallet's USDC token account; if that account doesn't exist yet, swaps run without a fee. The UI shows amounts after fees.

## API

| Endpoint | Description |
|---|---|
| `GET /api/wallet/{address}/report` | Classified list of every token account, with reasons and reclaimable rent |
| `GET /api/token/{mint}/xray` | Token X-ray: score, checks, exit quotes, holders and pools |
| `GET /api/wallet/{address}/autopsy` | PnL totals plus the worst losing tokens, each with a cause, verdict and red flags |
| `GET /api/og/{address}.png` | 1200x630 share card for the autopsy |
| `POST /api/cleanup/build` | Body `{"owner", "accounts": [token account pubkeys]}`. Returns unsigned base64 swap and close transactions, plus skipped accounts with reasons |

The build endpoint re-scans the wallet server-side and only acts on accounts its own classification allows, so a client can't make it burn a kept token.

## Project layout

```
backend/src/sol_cleanup/
  coingecko.py   Coingecko onchain client and response parsing
  solana_rpc.py  Token account scan and blockhash
  classify.py    Dead / sellable / risky / kept rules
  txbuilder.py   Burn and close instructions, size-limited packing
  jupiter.py     Quote and swap transactions
  service.py     Report and build orchestration
  main.py        FastAPI app
frontend/src/    React + Solana wallet-adapter UI
```
