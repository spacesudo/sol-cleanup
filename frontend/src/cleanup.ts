import { Connection, VersionedTransaction } from '@solana/web3.js'

const fromBase64 = (b64: string) => VersionedTransaction.deserialize(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)))

async function waitForConfirmations(connection: Connection, signatures: string[], timeoutMs = 90_000) {
  const deadline = Date.now() + timeoutMs
  const results = new Map<string, boolean>()
  while (results.size < signatures.length && Date.now() < deadline) {
    const pending = signatures.filter((s) => !results.has(s))
    const { value } = await connection.getSignatureStatuses(pending)
    value.forEach((status, i) => {
      if (!status) return
      if (status.err) results.set(pending[i], false)
      else if (status.confirmationStatus === 'confirmed' || status.confirmationStatus === 'finalized')
        results.set(pending[i], true)
    })
    if (results.size < signatures.length) await new Promise((r) => setTimeout(r, 1500))
  }
  return signatures.map((s) => results.get(s) ?? false)
}

export async function signAndSend(
  connection: Connection,
  signAll: <T extends VersionedTransaction>(txs: T[]) => Promise<T[]>,
  encoded: string[],
): Promise<{ signature: string; ok: boolean }[]> {
  if (!encoded.length) return []
  const txs = encoded.map(fromBase64)
  // Building swaps can take a while; use a fresh blockhash so transactions don't expire before sending.
  const { blockhash } = await connection.getLatestBlockhash('confirmed')
  txs.forEach((tx) => (tx.message.recentBlockhash = blockhash))
  const signed = await signAll(txs)
  const signatures: string[] = []
  for (const tx of signed) {
    signatures.push(await connection.sendRawTransaction(tx.serialize(), { maxRetries: 3, preflightCommitment: 'confirmed' }))
  }
  const oks = await waitForConfirmations(connection, signatures)
  return signatures.map((signature, i) => ({ signature, ok: oks[i] }))
}
