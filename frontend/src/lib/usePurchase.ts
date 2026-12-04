import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../api/client';
import { newIdempotencyKey } from '../api/client';
import { qk, useBuySlot, useCreateOrder, useShop } from '../api/hooks';
import { ApiError } from '../api/client';
import type { CryptoAsset, Order, TonOrder } from '../api/types';
import { useErrorText, useToast } from '../components/ui';
import { useT } from '../i18n';
import { haptic, openInvoice } from './telegram';
import { connectedWallet, sendFromWallet } from './ton';

/**
 * Stars purchase flow:
 * 1) server creates an order + invoice link (createInvoiceLink, currency XTR)
 * 2) Telegram shows the native payment sheet (WebApp.openInvoice)
 * 3) credits are granted ONLY by the bot's successful_payment webhook on the server;
 *    here we poll the order until the server confirms it.
 */
/** Price of a manual check in stars (from the shop settings; 3 until they load). */
export function useCheckPrice() {
  return useShop().data?.check_price ?? 3;
}

export function usePurchase() {
  const create = useCreateOrder();
  const slot = useBuySlot();
  const qc = useQueryClient();
  const toast = useToast();
  const errText = useErrorText();
  const { t } = useT();
  const [busy, setBusy] = useState<string | null>(null);

  /** Telegram already took the stars: ask the server to confirm the order (it looks the payment
   * up in Telegram itself if the confirmation has not arrived yet) until it is credited. */
  async function waitPaid(orderId: string, tries = 30): Promise<Order | null> {
    for (let i = 0; i < tries; i++) {
      const o = await api<Order>(`/orders/${orderId}/sync`, { method: 'POST' }).catch(() => null);
      if (o && o.status !== 'created') return o;
      await new Promise((r) => setTimeout(r, i < 5 ? 800 : 2000));
    }
    return null;
  }

  /** Monitoring slots are paid from the balance, no invoice. */
  async function buySlot() {
    if (busy) return;
    setBusy('slot');
    try {
      await slot.mutateAsync(newIdempotencyKey());
      haptic.success();
      toast(t('shop.slotBought'), 'success');
    } catch (e) {
      haptic.error();
      toast(errText(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function buy(body: { kind: 'requests'; product_id?: number; quantity?: number }, tag: string) {
    if (busy) return;
    setBusy(tag);
    try {
      const { order_id, invoice_link } = await create.mutateAsync(body);
      const status = await openInvoice(invoice_link);
      if (status === 'cancelled') return toast(t('shop.cancelled'));
      if (status === 'failed') return toast(t('shop.failed'), 'error');
      toast(t('shop.paying'));
      const order = await waitPaid(order_id);
      if (order?.status === 'paid') {
        toast(`${t('shop.paid')}: +${t('common.requestsLong', { n: order.quantity })}`, 'success');
      } else if (!order) {
        toast(t('shop.slow'));
      }
    } catch (e) {
      toast(errText(e), 'error');
    } finally {
      setBusy(null);
      qc.invalidateQueries({ queryKey: qk.me });
      qc.invalidateQueries({ queryKey: qk.shop });
      qc.invalidateQueries({ queryKey: qk.monitors });
      qc.invalidateQueries({ queryKey: qk.orders });
      qc.invalidateQueries({ queryKey: qk.ledger });
    }
  }

  function refresh() {
    qc.invalidateQueries({ queryKey: qk.me });
    qc.invalidateQueries({ queryKey: qk.shop });
    qc.invalidateQueries({ queryKey: qk.orders });
    qc.invalidateQueries({ queryKey: qk.ledger });
    qc.invalidateQueries({ queryKey: ['ton-wallet'] });
  }

  /** GRAM / USDT top-up: the server quotes the amount at the market rate, the user's wallet sends it
   * with the order's comment (TON Connect), and the server credits the stars once it is on-chain. */
  async function buyCrypto(stars: number, asset: CryptoAsset, tag: string) {
    if (busy) return;
    setBusy(tag);
    try {
      let sender: string;
      try {
        sender = await connectedWallet();
      } catch {
        return toast(t('shop.cancelled'));
      }
      let o: TonOrder;
      try {
        o = await api<TonOrder>('/ton/orders', { method: 'POST', body: { stars, asset, sender }, idempotencyKey: true });
      } catch (e) {
        haptic.error();
        if (e instanceof ApiError && e.code === 'INSUFFICIENT_FUNDS') {
          const d = (e.details ?? {}) as { need?: string; have?: string };
          return toast(t('shop.usdtLow', { need: d.need ?? '?', have: d.have ?? '0' }), 'error');
        }
        if (e instanceof ApiError && e.code === 'PAYMENT_UNAVAILABLE') return toast(t('shop.cryptoOff'), 'error');
        return toast(errText(e), 'error');
      }
      try {
        await sendFromWallet(o);
      } catch {
        return toast(t('shop.cancelled'));
      }
      toast(t('shop.tonWaiting'));
      const order = await waitPaid(o.order_id, 45); // a block and the indexer take a few seconds
      if (order?.status === 'paid') {
        haptic.success();
        toast(`${t('shop.paid')}: +${t('common.requestsLong', { n: order.quantity })}`, 'success');
      } else {
        toast(t('shop.tonSlow'));
      }
    } catch (e) {
      haptic.error();
      toast(errText(e), 'error');
    } finally {
      setBusy(null);
      refresh();
    }
  }

  return { buy, buyCrypto, buySlot, busy };
}
