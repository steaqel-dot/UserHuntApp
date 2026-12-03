import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../api/client';
import { qk, useCreateOrder } from '../api/hooks';
import type { Order } from '../api/types';
import { useErrorText, useToast } from '../components/ui';
import { useT } from '../i18n';
import { openInvoice } from './telegram';

/**
 * Stars purchase flow:
 * 1) server creates an order + invoice link (createInvoiceLink, currency XTR)
 * 2) Telegram shows the native payment sheet (WebApp.openInvoice)
 * 3) credits are granted ONLY by the bot's successful_payment webhook on the server;
 *    here we poll the order until the server confirms it.
 */
export function usePurchase() {
  const create = useCreateOrder();
  const qc = useQueryClient();
  const toast = useToast();
  const errText = useErrorText();
  const { t } = useT();
  const [busy, setBusy] = useState<string | null>(null);

  async function waitPaid(orderId: string): Promise<Order | null> {
    for (let i = 0; i < 20; i++) {
      const o = await api<Order>(`/orders/${orderId}`);
      if (o.status !== 'created') return o;
      await new Promise((r) => setTimeout(r, 1500));
    }
    return null;
  }

  async function buy(body: { kind: 'requests'; product_id: number } | { kind: 'slot' }, tag: string) {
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
        toast(
          order.kind === 'slot' ? `${t('shop.paid')}: ${t('order.slot')}` : `${t('shop.paid')}: ${t('common.requestsLong', { n: order.quantity })}`,
          'success',
        );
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

  return { buy, busy };
}
