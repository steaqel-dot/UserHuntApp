import type { TonOrder } from '../api/types';
import { miniAppLink } from './telegram';

/** The wallet side of a GRAM / USDT top-up, through TON Connect. The SDK is loaded only when
 * someone actually pays in crypto, so it never weighs on the first screen. */

type TC = {
  connected: boolean;
  account: { address: string } | null;
  connectionRestored: Promise<boolean>;
  connectWallet(): Promise<unknown>;
  sendTransaction(tx: { validUntil: number; messages: TonOrder['messages'] }): Promise<unknown>;
};

let ui: Promise<TC> | null = null;

function connector(): Promise<TC> {
  if (import.meta.env.MODE === 'demo') {
    const fake: TC = {
      connected: true,
      account: { address: '0:' + '11'.repeat(32) },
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

/** Address of the connected wallet, connecting one first if needed. Throws if the user closes the list. */
export async function connectedWallet(): Promise<string> {
  const tc = await connector();
  await tc.connectionRestored;
  if (!tc.connected) await tc.connectWallet();
  if (!tc.account) throw new Error('no wallet');
  return tc.account.address;
}

/** Asks the wallet to send the order's messages. Throws if the user declines. */
export async function sendFromWallet(o: TonOrder) {
  const tc = await connector();
  const until = Math.min(Date.parse(o.expires_at) || Date.now() + 600_000, Date.now() + 600_000);
  await tc.sendTransaction({ validUntil: Math.floor(until / 1000), messages: o.messages });
}

/** Amount due for `stars` at `rate` (⭐ per coin), rounded up like the server does. */
export function due(stars: number, rate: number, asset: 'gram' | 'usdt') {
  const step = asset === 'gram' ? 1000 : 100; // 0.001 GRAM / 0.01 USDT
  const v = Math.ceil((stars / rate) * step) / step;
  return v.toFixed(asset === 'gram' ? 3 : 2).replace(/\.?0+$/, '');
}
