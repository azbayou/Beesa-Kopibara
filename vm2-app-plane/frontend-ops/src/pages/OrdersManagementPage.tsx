import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Bell,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Download,
  RefreshCw,
  Search,
  ShieldAlert,
  Store,
  Truck,
  X,
} from 'lucide-react';
import {
  canManageStore,
  fetchStoreOrders,
  fetchStoreSummary,
  findSellerByBranch,
  formatDateTime,
  formatIDR,
  KOPI_BARA_BRANCHES,
  ScopeContext,
  ShopOrder,
  StoreOrderStatus,
  StoreSummaryResponse,
  updateStoreOrderStatus,
} from '../services/api';

interface OrdersManagementPageProps {
  scopeContext: ScopeContext;
}

interface ToastBanner {
  type: 'success' | 'error';
  message: string;
}

const ORDER_PAGE_SIZE = 50;

const ORDER_ACTION_STATUSES: { value: StoreOrderStatus; label: string }[] = [
  { value: 'PACKED', label: 'Kemaskan' },
  { value: 'SHIPPED', label: 'Kirim' },
  { value: 'DELIVERED', label: 'Selesai' },
];

const PAYMENT_LABELS: Record<string, string> = {
  SALDO_KOPIBARA: 'Saldo Belanja',
  QRIS_KOPIBARA: 'QRIS',
  VA_KOPIBARA: 'Virtual Account',
};

const ORDER_STATUS_LABELS: Record<string, string> = {
  PAID: 'Lunas',
  PACKED: 'Dikemas',
  SHIPPED: 'Dikirim',
  DELIVERED: 'Selesai',
};

const SHIPPING_STATUS_LABELS: Record<string, string> = {
  PICKUP: 'Dijemput Kurir',
  IN_TRANSIT: 'Dalam Perjalanan',
  DELIVERED: 'Terkirim',
};

function orderStatusBadgeClass(status: string): string {
  switch (status) {
    case 'PAID':
      return 'bg-beesa-amber-soft text-beesa-amber-hover';
    case 'PACKED':
      return 'bg-beesa-teal-soft text-beesa-teal';
    case 'SHIPPED':
      return 'bg-beesa-surface-alt text-beesa-ink';
    case 'DELIVERED':
      return 'bg-beesa-ok-soft text-beesa-ok';
    default:
      return 'bg-beesa-surface-alt text-beesa-muted';
  }
}

export const OrdersManagementPage: React.FC<OrdersManagementPageProps> = ({
  scopeContext,
}) => {
  const allowed = canManageStore(scopeContext.scope);
  const isExecutive = scopeContext.scope === 'executive';

  const [execSellerFilter, setExecSellerFilter] = useState<string>('ALL');
  const activeSellerId = isExecutive
    ? execSellerFilter === 'ALL'
      ? undefined
      : execSellerFilter
    : findSellerByBranch(scopeContext.branchId)?.sellerId;

  const [summary, setSummary] = useState<StoreSummaryResponse | null>(null);
  const [orders, setOrders] = useState<ShopOrder[]>([]);
  const [ordersTotal, setOrdersTotal] = useState(0);
  const [ordersOffset, setOrdersOffset] = useState(0);
  const [orderStatusFilter, setOrderStatusFilter] = useState<'ALL' | StoreOrderStatus>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastBanner | null>(null);

  const summarySeqRef = useRef(0);
  const ordersSeqRef = useRef(0);
  const scopeKey = `${scopeContext.scope}:${scopeContext.branchId}:${activeSellerId || 'ALL'}`;
  const lastScopeKeyRef = useRef<string>(scopeKey);

  useEffect(() => {
    if (!isExecutive) {
      setExecSellerFilter('ALL');
    }
  }, [isExecutive]);

  useEffect(() => {
    if (lastScopeKeyRef.current !== scopeKey) {
      lastScopeKeyRef.current = scopeKey;
      setOrdersOffset(0);
    }
  }, [scopeKey]);

  const loadOrdersAndSummary = useCallback(async () => {
    const sumReqId = ++summarySeqRef.current;
    const ordReqId = ++ordersSeqRef.current;

    if (!allowed) {
      setSummary(null);
      setOrders([]);
      setOrdersTotal(0);
      setError(null);
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const [summaryRes, ordersRes] = await Promise.all([
        fetchStoreSummary(scopeContext, activeSellerId),
        fetchStoreOrders(scopeContext, {
          seller_id: activeSellerId,
          order_status: orderStatusFilter === 'ALL' ? undefined : orderStatusFilter,
          limit: ORDER_PAGE_SIZE,
          offset: ordersOffset,
        }),
      ]);
      if (sumReqId === summarySeqRef.current) {
        setSummary(summaryRes);
      }
      if (ordReqId === ordersSeqRef.current) {
        setError(null);
        setOrders(ordersRes.items);
        setOrdersTotal(ordersRes.total);
      }
    } catch (err) {
      if (ordReqId === ordersSeqRef.current) {
        setError(
          err instanceof Error
            ? err.message
            : 'Gagal memuat pesanan & resi pengiriman Kopibara.'
        );
      }
    } finally {
      if (ordReqId === ordersSeqRef.current) {
        setLoading(false);
      }
    }
  }, [activeSellerId, allowed, orderStatusFilter, ordersOffset, scopeContext]);

  useEffect(() => {
    void loadOrdersAndSummary();
  }, [loadOrdersAndSummary]);

  const handleOrderStatusChange = async (
    order: ShopOrder,
    nextStatus: StoreOrderStatus
  ) => {
    if (order.order_status === nextStatus || busyOrderId) return;
    setBusyOrderId(order.id);
    setToast(null);
    try {
      const updated = await updateStoreOrderStatus(
        scopeContext,
        order.id,
        order.seller_id,
        nextStatus
      );
      setOrders((prev) =>
        prev.map((item) => (item.id === order.id ? { ...item, ...updated } : item))
      );
      const waSent = Boolean(
        updated.status_waha_notified ?? updated.waha_notification_sent
      );
      const resiInfo = updated.shipment?.tracking_number
        ? ` Resi ${updated.shipment.courier_name}: ${updated.shipment.tracking_number}.`
        : '';
      setToast({
        type: 'success',
        message: `Pesanan ${updated.id} diperbarui ke ${
          ORDER_STATUS_LABELS[updated.order_status] || updated.order_status
        }.${resiInfo} ${
          waSent ? 'Notifikasi WhatsApp terkirim.' : 'Notifikasi WhatsApp tertunda.'
        }`,
      });
      void loadOrdersAndSummary();
    } catch (err) {
      setToast({
        type: 'error',
        message:
          err instanceof Error
            ? err.message
            : `Gagal memperbarui status pesanan ${order.id}.`,
      });
    } finally {
      setBusyOrderId(null);
    }
  };

  const filteredOrders = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return orders;
    return orders.filter((order) => {
      const itemsText = (order.items || [])
        .map((i) => i.name)
        .join(' ')
        .toLowerCase();
      return (
        order.id.toLowerCase().includes(q) ||
        order.buyer_name.toLowerCase().includes(q) ||
        order.kota.toLowerCase().includes(q) ||
        itemsText.includes(q) ||
        (order.shipment?.tracking_number || '').toLowerCase().includes(q)
      );
    });
  }, [orders, searchQuery]);

  const handleExportCsv = () => {
    const headers = [
      'No_Pesanan',
      'Waktu',
      'Cabang',
      'Pelanggan',
      'Item',
      'Total_IDR',
      'Metode_Bayar',
      'Status_Pesanan',
      'Kurir',
      'No_Resi',
      'Status_Pengiriman',
    ];
    const rows = filteredOrders.map((o) => [
      o.id,
      o.created_at,
      `Kopibara ${o.kota}`,
      o.buyer_name,
      (o.items || []).map((it) => `${it.name} x${it.qty}`).join('; '),
      o.total_amount,
      PAYMENT_LABELS[o.payment_method] || o.payment_method,
      ORDER_STATUS_LABELS[o.order_status] || o.order_status,
      o.shipment?.courier_name || '-',
      o.shipment?.tracking_number || '-',
      o.shipment?.current_status || '-',
    ]);
    const csv = [headers, ...rows]
      .map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(','))
      .join('\n');
    const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `kopibara-pesanan-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  if (!allowed) {
    return (
      <div className="space-y-6">
        <h1 className="text-[22px] font-semibold tracking-tight text-beesa-ink sm:text-[24px]">
          Pesanan &amp; Pengiriman
        </h1>
        <div
          role="status"
          className="flex items-start gap-3 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft p-5 text-xs text-beesa-ink"
        >
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-beesa-amber" strokeWidth={1.6} />
          <div>
            <p className="font-semibold text-beesa-ink">
              Akses Terbatas untuk Analis Regional
            </p>
            <p className="mt-1 leading-relaxed text-beesa-muted">
              Peran Analis Regional hanya dapat melihat{' '}
              <strong className="text-beesa-ink">Dashboard</strong> dan{' '}
              <strong className="text-beesa-ink">Bee Assistant</strong>.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const stats = summary?.stats;
  const totalPaid = stats?.orders_paid ?? 0;
  const totalPacked = stats?.orders_packed ?? 0;
  const totalShipped = stats?.orders_shipped ?? 0;
  const totalDelivered = stats?.orders_delivered ?? 0;
  const inProgressCount = totalPaid + totalPacked + totalShipped;

  const tabs: { key: 'ALL' | StoreOrderStatus; label: string; count?: number }[] = [
    { key: 'ALL', label: 'Semua Pesanan', count: stats?.total_orders },
    { key: 'PAID', label: 'Lunas', count: stats?.orders_paid },
    { key: 'PACKED', label: 'Dikemas', count: stats?.orders_packed },
    { key: 'SHIPPED', label: 'Dikirim', count: stats?.orders_shipped },
    { key: 'DELIVERED', label: 'Selesai', count: stats?.orders_delivered },
  ];

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[24px]">
            Pesanan &amp; Pengiriman
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isExecutive && (
            <select
              aria-label="Filter Cabang Pesanan"
              value={execSellerFilter}
              onChange={(e) => setExecSellerFilter(e.target.value)}
              className="h-8 rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 text-xs font-semibold text-beesa-ink focus:border-beesa-amber focus:outline-none"
            >
              <option value="ALL">Semua Cabang Kopibara</option>
              {KOPI_BARA_BRANCHES.map((b) => (
                <option key={b.sellerId} value={b.sellerId}>
                  {b.name} ({b.kota})
                </option>
              ))}
            </select>
          )}

          <button
            type="button"
            disabled={filteredOrders.length === 0}
            onClick={handleExportCsv}
            className="inline-flex h-8 items-center gap-1.5 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 text-xs font-semibold text-beesa-ink transition hover:border-beesa-slate-deep hover:bg-beesa-surface-alt disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5 text-beesa-muted" strokeWidth={1.8} />
            <span>Ekspor CSV</span>
          </button>

          <button
            type="button"
            onClick={() => void loadOrdersAndSummary()}
            disabled={loading}
            title="Muat Ulang"
            aria-label="Muat Ulang"
            className="inline-flex h-8 w-8 items-center justify-center rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-50"
          >
            <RefreshCw
              className={`h-[18px] w-[18px] ${loading ? 'animate-spin' : ''}`}
              strokeWidth={1.8}
            />
          </button>
        </div>
      </div>

      {/* Status Tabs */}
      <div className="flex flex-wrap gap-5 border-b border-beesa-border text-xs">
        {tabs.map((tab) => {
          const isActive = orderStatusFilter === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => {
                setOrdersOffset(0);
                setOrderStatusFilter(tab.key);
              }}
              className={`border-b-2 pb-2.5 transition ${
                isActive
                  ? 'border-beesa-slate-deep font-semibold text-beesa-ink'
                  : 'border-transparent text-beesa-muted hover:text-beesa-ink'
              }`}
            >
              {tab.label}
              {tab.count !== undefined ? ` (${tab.count})` : ''}
            </button>
          );
        })}
      </div>

      {/* Search Bar */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[240px] flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-beesa-muted"
            strokeWidth={1.7}
          />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Cari No. Pesanan, nama pelanggan, resi 3PL, atau item..."
            className="w-full rounded-[2px] border border-beesa-border bg-beesa-surface py-1.5 pl-8 pr-3 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
          />
        </div>
      </div>

      {/* 4 KPI Bar */}
      <div className="grid grid-cols-1 divide-y divide-beesa-border rounded-[2px] border border-beesa-border bg-beesa-surface sm:grid-cols-2 sm:divide-x sm:divide-y-0 lg:grid-cols-4">
        <div className="p-4">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Omzet Etalase</span>
            <Store className="h-4 w-4 text-beesa-amber" strokeWidth={1.7} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {stats ? formatIDR(stats.total_omzet) : '...'}
          </p>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Total Pesanan</span>
            <ClipboardList className="h-4 w-4 text-beesa-slate" strokeWidth={1.7} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {stats ? stats.total_orders : '...'}
          </p>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Diproses / Dikirim</span>
            <Truck className="h-4 w-4 text-beesa-teal" strokeWidth={1.7} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-amber-hover tabular-nums">
            {stats ? inProgressCount : '...'}
          </p>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Selesai Terkirim</span>
            <CheckCircle2 className="h-4 w-4 text-beesa-ok" strokeWidth={1.7} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ok tabular-nums">
            {stats ? totalDelivered : '...'}
          </p>
        </div>
      </div>

      {toast && (
        <div
          role="alert"
          className={`flex items-start justify-between rounded-[2px] border px-4 py-3 text-xs ${
            toast.type === 'success'
              ? 'border-beesa-ok/35 bg-beesa-ok-soft text-beesa-ok'
              : 'border-rose-300 bg-rose-50 text-rose-800'
          }`}
        >
          <div className="flex items-center gap-2">
            {toast.type === 'success' ? (
              <CheckCircle2 className="h-4 w-4 shrink-0" strokeWidth={1.6} />
            ) : (
              <AlertCircle className="h-4 w-4 shrink-0" strokeWidth={1.6} />
            )}
            <span>{toast.message}</span>
          </div>
          <button
            type="button"
            onClick={() => setToast(null)}
            aria-label="Tutup notifikasi"
            className="ml-4 text-current opacity-70 hover:opacity-100"
          >
            <X className="h-4 w-4" strokeWidth={1.6} />
          </button>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-[2px] border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.6} />
          <span>{error}</span>
        </div>
      )}

      {/* Orders & 3PL Shipment Ledger */}
      <section className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="bg-beesa-surface-alt text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <tr>
                <th className="border-b border-beesa-border px-4 py-3">Pesanan &amp; Cabang</th>
                <th className="border-b border-beesa-border px-4 py-3">Pelanggan</th>
                <th className="border-b border-beesa-border px-4 py-3">Item</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Total</th>
                <th className="border-b border-beesa-border px-4 py-3">Status &amp; Pengiriman 3PL</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Aksi Pemenuhan</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-beesa-border">
              {loading && orders.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-beesa-muted">
                    Memuat pesanan &amp; resi pengiriman...
                  </td>
                </tr>
              ) : filteredOrders.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-beesa-muted">
                    Belum ada pesanan masuk pada filter ini.
                  </td>
                </tr>
              ) : (
                filteredOrders.map((order) => {
                  const isBusy = busyOrderId === order.id;
                  return (
                    <tr key={order.id} className="align-top hover:bg-beesa-surface-alt/60">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-beesa-ink tabular-nums">
                          {order.id}
                        </div>
                        <div className="mt-0.5 text-xs font-semibold text-beesa-amber-hover">
                          Kopibara {order.kota}
                        </div>
                        <div className="mt-0.5 text-xs text-beesa-muted">
                          {formatDateTime(order.created_at)}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-xs">
                        <div className="font-semibold text-beesa-ink">
                          {order.buyer_name}
                        </div>
                        <div className="text-beesa-ink tabular-nums">
                          {order.buyer_phone}
                        </div>
                        <div className="mt-0.5 max-w-[220px] text-beesa-muted">
                          {order.buyer_address}, {order.buyer_city}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-xs">
                        <ul className="space-y-1">
                          {(order.items || []).map((item, idx) => (
                            <li
                              key={`${order.id}-${item.product_id}-${idx}`}
                              className="text-beesa-ink"
                            >
                              <span className="font-medium">{item.name}</span>{' '}
                              <span className="text-beesa-muted">&times;{item.qty}</span>
                            </li>
                          ))}
                        </ul>
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right">
                        <div className="text-xs font-bold text-beesa-ink tabular-nums">
                          {formatIDR(order.total_amount)}
                        </div>
                        <div className="text-xs text-beesa-muted">
                          {PAYMENT_LABELS[order.payment_method] || order.payment_method}
                        </div>
                      </td>

                      <td className="px-4 py-3">
                        <span
                          className={`inline-block rounded-[2px] px-2 py-0.5 text-xs font-bold uppercase tracking-[0.04em] ${orderStatusBadgeClass(
                            order.order_status
                          )}`}
                        >
                          {ORDER_STATUS_LABELS[order.order_status] || order.order_status}
                        </span>
                        {order.shipment && (
                          <div className="mt-1.5 rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-2 py-1.5 text-xs">
                            <div className="font-semibold text-beesa-ink">
                              {order.shipment.courier_name} &middot;{' '}
                              <span className="font-mono text-beesa-amber-hover">
                                {order.shipment.tracking_number}
                              </span>
                            </div>
                            <div className="mt-0.5 font-medium text-beesa-muted">
                              {SHIPPING_STATUS_LABELS[order.shipment.current_status] ||
                                order.shipment.current_status}
                              {order.shipment.events && order.shipment.events.length > 0 && (
                                <span>
                                  {' — '}
                                  {
                                    order.shipment.events[
                                      order.shipment.events.length - 1
                                    ].location
                                  }
                                </span>
                              )}
                            </div>
                          </div>
                        )}
                        <div className="mt-1.5 flex items-center gap-1 text-xs text-beesa-muted">
                          <Bell
                            className={`h-3 w-3 ${
                              order.waha_notified ? 'text-beesa-ok' : 'text-beesa-muted'
                            }`}
                            strokeWidth={1.6}
                          />
                          <span>
                            {order.waha_notified
                              ? 'Notifikasi WhatsApp terkirim'
                              : 'Notifikasi WhatsApp tertunda'}
                          </span>
                        </div>
                      </td>

                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          {ORDER_ACTION_STATUSES.map((act) => {
                            const isCurrent = order.order_status === act.value;
                            return (
                              <button
                                key={act.value}
                                type="button"
                                disabled={isCurrent || isBusy}
                                onClick={() =>
                                  void handleOrderStatusChange(order, act.value)
                                }
                                className={`rounded-[2px] border px-2.5 py-1 text-xs font-semibold transition ${
                                  isCurrent
                                    ? 'cursor-default border-beesa-border bg-beesa-surface-alt text-beesa-muted'
                                    : 'border-beesa-border bg-beesa-surface text-beesa-ink hover:border-beesa-slate-deep hover:bg-beesa-slate-deep hover:text-white disabled:opacity-50'
                                }`}
                              >
                                {act.label}
                              </button>
                            );
                          })}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {ordersTotal > ORDER_PAGE_SIZE && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-beesa-border bg-beesa-surface-alt px-4 py-2.5 text-xs text-beesa-muted">
            <span>
              Menampilkan {ordersOffset + 1}&ndash;
              {Math.min(ordersOffset + orders.length, ordersTotal)} dari{' '}
              <strong className="text-beesa-ink">{ordersTotal}</strong> pesanan
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={ordersOffset === 0 || loading}
                onClick={() =>
                  setOrdersOffset((prev) => Math.max(0, prev - ORDER_PAGE_SIZE))
                }
                className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                <span>Sebelumnya</span>
              </button>
              <button
                type="button"
                disabled={ordersOffset + ORDER_PAGE_SIZE >= ordersTotal || loading}
                onClick={() => setOrdersOffset((prev) => prev + ORDER_PAGE_SIZE)}
                className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:opacity-40"
              >
                <span>Berikutnya</span>
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
};
