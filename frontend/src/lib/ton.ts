import type { TonOrder } from '../api/types';
import { miniAppLink } from './telegram';

/** The wallet side of a GRAM top-up, through TON Connect. The SDK is loaded only when someone
 * actually pays in GRAM, so it never weighs on the first screen. */

type TC = {
  connected: boolean;
  connectionRestored: Promise<boolean>;
  connectWallet(): Promise<unknown>;
  sendTransaction(tx: { validUntil: number; messages: { address: string; amount: string; payload?: string }[] }): Promise<unknown>;
};

let ui: Promise<TC> | null = null;

function connector(): Promise<TC> {
  if (import.meta.env.MODE === 'demo') {
    const fake: TC = {
      connected: true,
      connectionRestored: Promise.resolve(true),
      connectWallet: async () => null,
      sendTransaction: () => new Promise((r) => setTimeout(r, 1200)),
    };
    return Promise.resolve(fake);
  }
  ui ??= import('@tonconnect/ui').then(({ TonConnectUI }) => {
    const base = ((import.meta.env.VITE_API_BASE as string | undefined) || location.origin).replace(/\/$/, '');
    const tc = new TonConnectUI({ manifestUrl: `${base}/api/ton/manifest.json` });
    const back = miniAppLink();
    if (back.startsWith('https://')) tc.uiOptions = { actionsConfiguration: { twaReturnUrl: back as `${string}://${string}` } };
    return tc as unknown as TC;
  });
  return ui;
}

/** Connects a wallet if needed and asks it to send the quoted amount with the order's comment.
 * Throws if the user closes the wallet or declines. */
export async function payWithWallet(o: TonOrder) {
  const tc = await connector();
  await tc.connectionRestored;
  if (!tc.connected) await tc.connectWallet();
  const until = Math.min(Date.parse(o.expires_at) || Date.now() + 600_000, Date.now() + 600_000);
  await tc.sendTransaction({
    validUntil: Math.floor(until / 1000),
    messages: [{ address: o.address, amount: o.amount_nano, payload: o.payload }],
  });
}

/** "1.234" from nanotons, trimmed. */
export function gram(nano: number | string) {
  const v = Number(nano) / 1e9;
  return v.toFixed(3).replace(/\.?0+$/, '');
}
