export type OrderCategoryKey = 'ALL' | 'BELUM_BAYAR' | 'DIKEMAS' | 'DIKIRIM' | 'SELESAI';

export interface OrderCategoryTab {
  key: OrderCategoryKey;
  label: string;
}

export const ORDER_CATEGORY_TABS: readonly OrderCategoryTab[] = [
  { key: 'ALL', label: 'Semua' },
  { key: 'BELUM_BAYAR', label: 'Belum Bayar' },
  { key: 'DIKEMAS', label: 'Dikemas' },
  { key: 'DIKIRIM', label: 'Dikirim' },
  { key: 'SELESAI', label: 'Selesai' },
];

export interface OrderCategorizable {
  payment_status?: string;
  order_status: string;
}

export interface OrderDraftSource extends OrderCategorizable {
  id: string;
  kota: string;
  total_amount: number;
  items: Array<{ name: string; qty: number }>;
  shipment?: {
    courier_name: string;
    tracking_number: string;
  } | null;
}

export interface CheckoutContactValidation {
  ok: boolean;
  missingName: boolean;
  missingPhone: boolean;
  trimmedName: string;
  trimmedPhone: string;
  error: string;
}

const ORDER_STATUS_DRAFT_LABELS: Record<string, string> = {
  BELUM_BAYAR: 'Belum Bayar',
  PAID: 'Lunas',
  PACKED: 'Dikemas',
  SHIPPED: 'Dikirim',
  DELIVERED: 'Selesai',
};

function isUnpaidStatus(order: OrderCategorizable): boolean {
  const payment = String(order.payment_status || '').toUpperCase();
  const status = String(order.order_status || '').toUpperCase();
  return (
    payment === 'UNPAID' ||
    payment === 'PENDING' ||
    status === 'UNPAID' ||
    status === 'PENDING'
  );
}

export function classifyOrderCategory(
  order: OrderCategorizable
): Exclude<OrderCategoryKey, 'ALL'> {
  if (isUnpaidStatus(order)) {
    return 'BELUM_BAYAR';
  }
  const status = String(order.order_status || '').toUpperCase();
  if (status === 'DELIVERED') {
    return 'SELESAI';
  }
  if (status === 'SHIPPED') {
    return 'DIKIRIM';
  }
  return 'DIKEMAS';
}

export function filterOrdersByCategory<T extends OrderCategorizable>(
  orders: T[],
  category: OrderCategoryKey
): T[] {
  if (category === 'ALL') {
    return orders;
  }
  return orders.filter((order) => classifyOrderCategory(order) === category);
}

export function countOrdersByCategory<T extends OrderCategorizable>(
  orders: T[]
): Record<OrderCategoryKey, number> {
  const counts: Record<OrderCategoryKey, number> = {
    ALL: orders.length,
    BELUM_BAYAR: 0,
    DIKEMAS: 0,
    DIKIRIM: 0,
    SELESAI: 0,
  };
  for (const order of orders) {
    const key = classifyOrderCategory(order);
    counts[key] += 1;
  }
  return counts;
}

export function formatOrderChatDraft(order: OrderDraftSource): string {
  const itemsSummary = order.items.map((it) => `${it.qty}× ${it.name}`).join(', ');
  const totalFormatted = 'Rp ' + Math.round(order.total_amount || 0).toLocaleString('id-ID');
  const rawStatus = isUnpaidStatus(order)
    ? 'BELUM_BAYAR'
    : String(order.order_status || '').toUpperCase();
  const statusLabel = ORDER_STATUS_DRAFT_LABELS[rawStatus] || order.order_status;
  const trackingPart = order.shipment?.tracking_number
    ? ` · Resi ${order.shipment.courier_name} ${order.shipment.tracking_number}`
    : '';
  return `Halo Barista Kopibara ${order.kota}, saya ingin bertanya mengenai pesanan #${order.id} (${itemsSummary} · Total ${totalFormatted} · Status: ${statusLabel}${trackingPart}). `;
}

export function validateCheckoutContact(
  rawName: string,
  rawPhone: string
): CheckoutContactValidation {
  const trimmedName = rawName.trim();
  const trimmedPhone = rawPhone.trim();
  const missingName = trimmedName.length === 0;
  const missingPhone = trimmedPhone.length === 0;

  if (missingName || missingPhone) {
    return {
      ok: false,
      missingName,
      missingPhone,
      trimmedName,
      trimmedPhone,
      error: 'Nama dan nomor WhatsApp wajib diisi sebelum memproses pesanan.',
    };
  }

  if (trimmedName.length < 2) {
    return {
      ok: false,
      missingName: true,
      missingPhone: false,
      trimmedName,
      trimmedPhone,
      error: 'Nama penerima minimal 2 karakter.',
    };
  }

  return {
    ok: true,
    missingName: false,
    missingPhone: false,
    trimmedName,
    trimmedPhone,
    error: '',
  };
}
