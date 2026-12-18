import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Bell,
  Box,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  MessageSquare,
  PackagePlus,
  Plus,
  RefreshCw,
  Save,
  Search,
  ShieldAlert,
  Store,
  Trash2,
  X,
} from 'lucide-react';
import {
  canManageStore,
  createStoreProduct,
  fetchStoreOrders,
  fetchStoreProducts,
  fetchStoreSummary,
  findSellerByBranch,
  formatDateTime,
  formatIDR,
  KOPI_BARA_BRANCHES,
  KOPI_BARA_CATEGORIES,
  ScopeContext,
  ShopOrder,
  ShopProduct,
  StoreOrderStatus,
  StoreSummaryResponse,
  updateStoreOrderStatus,
  updateStoreProduct,
} from '../services/api';
import { productFallbackSvg } from '../services/shopApi';

interface StoreManagementPageProps {
  scopeContext: ScopeContext;
}

interface ToastBanner {
  type: 'success' | 'error';
  message: string;
}

interface SpecPair {
  id: string;
  key: string;
  value: string;
}

const ORDER_PAGE_SIZE = 50;
const PRODUCT_PAGE_SIZE = 100;

const ORDER_STATUS_FILTERS: { value: 'ALL' | StoreOrderStatus; label: string }[] = [
  { value: 'ALL', label: 'Semua Status' },
  { value: 'PAID', label: 'Lunas' },
  { value: 'PACKED', label: 'Dikemas' },
  { value: 'SHIPPED', label: 'Dikirim' },
  { value: 'DELIVERED', label: 'Selesai' },
];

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

function parseSpecValue(raw: string): string | number | boolean {
  const trimmed = raw.trim();
  if (trimmed === 'true') return true;
  if (trimmed === 'false') return false;
  if (/^-?\d+(\.\d+)?$/.test(trimmed)) {
    const num = Number(trimmed);
    if (Number.isFinite(num)) return num;
  }
  return trimmed;
}

function sortLowStockFirst(items: ShopProduct[]): ShopProduct[] {
  return [...items].sort((a, b) => {
    const aLow = a.stock <= 5;
    const bLow = b.stock <= 5;
    if (aLow !== bLow) return aLow ? -1 : 1;
    if (aLow && bLow) return a.stock - b.stock;
    return 0;
  });
}

export const StoreManagementPage: React.FC<StoreManagementPageProps> = ({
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

  const [products, setProducts] = useState<ShopProduct[]>([]);
  const [productsTotal, setProductsTotal] = useState(0);
  const [productsOffset, setProductsOffset] = useState(0);
  const [productQuery, setProductQuery] = useState('');
  const [debouncedProductQuery, setDebouncedProductQuery] = useState('');
  const [productCategory, setProductCategory] = useState<string>('ALL');

  const [stockDrafts, setStockDrafts] = useState<Record<string, string>>({});
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);
  const [busyProductId, setBusyProductId] = useState<string | null>(null);

  const [loadingSummaryOrders, setLoadingSummaryOrders] = useState(false);
  const [loadingProducts, setLoadingProducts] = useState(false);
  const loading = loadingSummaryOrders || loadingProducts;
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastBanner | null>(null);

  const summarySeqRef = useRef(0);
  const ordersSeqRef = useRef(0);
  const productsSeqRef = useRef(0);
  const scopeKey = `${scopeContext.scope}:${scopeContext.branchId}:${activeSellerId || 'ALL'}`;
  const lastScopeKeyRef = useRef<string>(scopeKey);

  // Add Product Modal State
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [formSellerId, setFormSellerId] = useState<string>(KOPI_BARA_BRANCHES[0].sellerId);
  const [formSku, setFormSku] = useState('');
  const [formName, setFormName] = useState('');
  const [formCategory, setFormCategory] = useState<string>(KOPI_BARA_CATEGORIES[0]);
  const [formPrice, setFormPrice] = useState('');
  const [formOriginalPrice, setFormOriginalPrice] = useState('');
  const [formStock, setFormStock] = useState('20');
  const [formDescription, setFormDescription] = useState('');
  const [formTags, setFormTags] = useState('');
  const [formIsCore, setFormIsCore] = useState(false);
  const [specsMode, setSpecsMode] = useState<'pairs' | 'json'>('pairs');
  const [specPairs, setSpecPairs] = useState<SpecPair[]>([
    { id: 'sp-1', key: 'origin', value: '' },
    { id: 'sp-2', key: 'berat', value: '' },
  ]);
  const [rawSpecsJson, setRawSpecsJson] = useState(
    '{\n  "origin": "Gayo Aceh",\n  "berat": "250g"\n}'
  );

  useEffect(() => {
    if (!isExecutive) {
      setExecSellerFilter('ALL');
    }
  }, [isExecutive]);

  useEffect(() => {
    if (lastScopeKeyRef.current !== scopeKey) {
      lastScopeKeyRef.current = scopeKey;
      setOrdersOffset(0);
      setProductsOffset(0);
    }
  }, [scopeKey]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedProductQuery(productQuery.trim());
      setProductsOffset(0);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [productQuery]);

  const refreshSummary = useCallback(async () => {
    if (!allowed) return;
    const sumReqId = ++summarySeqRef.current;
    try {
      const summaryRes = await fetchStoreSummary(scopeContext, activeSellerId);
      if (sumReqId !== summarySeqRef.current) return;
      setSummary(summaryRes);
    } catch {
      // Keep existing summary on background stat refresh failure
    }
  }, [activeSellerId, allowed, scopeContext]);

  const loadOrdersAndSummary = useCallback(async () => {
    const sumReqId = ++summarySeqRef.current;
    const ordReqId = ++ordersSeqRef.current;

    if (!allowed) {
      setSummary(null);
      setOrders([]);
      setOrdersTotal(0);
      setError(null);
      setLoadingSummaryOrders(false);
      return;
    }

    setLoadingSummaryOrders(true);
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
            : 'Gagal memuat pesanan & ringkasan cabang Kopibara.'
        );
      }
    } finally {
      if (ordReqId === ordersSeqRef.current) {
        setLoadingSummaryOrders(false);
      }
    }
  }, [activeSellerId, allowed, orderStatusFilter, ordersOffset, scopeContext]);

  const loadProducts = useCallback(async () => {
    const prodReqId = ++productsSeqRef.current;

    if (!allowed) {
      setProducts([]);
      setProductsTotal(0);
      setStockDrafts({});
      setLoadingProducts(false);
      return;
    }

    setLoadingProducts(true);
    setError(null);
    try {
      const productsRes = await fetchStoreProducts(scopeContext, {
        q: debouncedProductQuery || undefined,
        category: productCategory === 'ALL' ? undefined : productCategory,
        seller_id: activeSellerId,
        include_inactive: true,
        limit: PRODUCT_PAGE_SIZE,
        offset: productsOffset,
      });
      if (prodReqId !== productsSeqRef.current) return;

      setError(null);
      setProducts(sortLowStockFirst(productsRes.items));
      setProductsTotal(productsRes.total);

      const nextDrafts: Record<string, string> = {};
      for (const prod of productsRes.items) {
        nextDrafts[prod.id] = String(prod.stock);
      }
      setStockDrafts(nextDrafts);
    } catch (err) {
      if (prodReqId !== productsSeqRef.current) return;
      setError(
        err instanceof Error ? err.message : 'Gagal memuat katalog produk Kopibara.'
      );
    } finally {
      if (prodReqId === productsSeqRef.current) {
        setLoadingProducts(false);
      }
    }
  }, [
    activeSellerId,
    allowed,
    debouncedProductQuery,
    productCategory,
    productsOffset,
    scopeContext,
  ]);

  const loadAll = useCallback(async () => {
    await Promise.all([loadOrdersAndSummary(), loadProducts()]);
  }, [loadOrdersAndSummary, loadProducts]);

  useEffect(() => {
    void loadOrdersAndSummary();
  }, [loadOrdersAndSummary]);

  useEffect(() => {
    void loadProducts();
  }, [loadProducts]);

  const openCreateModal = () => {
    const defaultSeller =
      activeSellerId ||
      findSellerByBranch(scopeContext.branchId)?.sellerId ||
      KOPI_BARA_BRANCHES[0].sellerId;
    setFormSellerId(defaultSeller);
    setFormSku('');
    setFormName('');
    setFormCategory(KOPI_BARA_CATEGORIES[0]);
    setFormPrice('');
    setFormOriginalPrice('');
    setFormStock('20');
    setFormDescription('');
    setFormTags('');
    setFormIsCore(false);
    setSpecsMode('pairs');
    setSpecPairs([
      { id: 'sp-1', key: 'origin', value: '' },
      { id: 'sp-2', key: 'berat', value: '' },
    ]);
    setRawSpecsJson('{\n  "origin": "Gayo Aceh",\n  "berat": "250g"\n}');
    setCreateOpen(true);
  };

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
        }.${resiInfo} ${waSent ? 'Notifikasi WhatsApp terkirim.' : 'Notifikasi WhatsApp tertunda.'}`,
      });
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

  const handleSaveStock = async (product: ShopProduct) => {
    const rawVal = stockDrafts[product.id] ?? String(product.stock);
    if (rawVal.trim() === '') {
      setToast({
        type: 'error',
        message: `Stok untuk ${product.name} tidak boleh kosong.`,
      });
      return;
    }
    const nextStock = Number(rawVal);
    if (!Number.isInteger(nextStock) || nextStock < 0 || nextStock > 100000) {
      setToast({
        type: 'error',
        message: `Stok untuk ${product.name} harus bilangan bulat 0–100000.`,
      });
      return;
    }

    setBusyProductId(product.id);
    setToast(null);
    try {
      const updated = await updateStoreProduct(scopeContext, product.id, {
        stock: nextStock,
      });
      setProducts((prev) =>
        sortLowStockFirst(prev.map((p) => (p.id === product.id ? updated : p)))
      );
      setToast({
        type: 'success',
        message: `Stok ${updated.name} diperbarui menjadi ${updated.stock} unit.`,
      });
      void refreshSummary();
    } catch (err) {
      setToast({
        type: 'error',
        message:
          err instanceof Error
            ? err.message
            : `Gagal memperbarui stok ${product.name}.`,
      });
    } finally {
      setBusyProductId(null);
    }
  };

  const handleToggleProductActive = async (product: ShopProduct) => {
    setBusyProductId(product.id);
    setToast(null);
    try {
      const updated = await updateStoreProduct(scopeContext, product.id, {
        is_active: !product.is_active,
      });
      setProducts((prev) =>
        sortLowStockFirst(prev.map((p) => (p.id === product.id ? updated : p)))
      );
      setToast({
        type: 'success',
        message: `${updated.name} sekarang berstatus ${
          updated.is_active ? 'Aktif' : 'Nonaktif'
        }.`,
      });
      void refreshSummary();
    } catch (err) {
      setToast({
        type: 'error',
        message:
          err instanceof Error
            ? err.message
            : `Gagal mengubah status aktif ${product.name}.`,
      });
    } finally {
      setBusyProductId(null);
    }
  };

  const handleCreateProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    setToast(null);

    const parsedPrice = Number(formPrice);
    const parsedStock = Number(formStock);
    const parsedOrig = formOriginalPrice.trim() ? Number(formOriginalPrice) : null;

    if (formName.trim().length < 2) {
      setToast({ type: 'error', message: 'Nama produk minimal 2 karakter.' });
      return;
    }
    if (formDescription.trim().length < 5) {
      setToast({ type: 'error', message: 'Deskripsi produk minimal 5 karakter.' });
      return;
    }
    if (!Number.isFinite(parsedPrice) || parsedPrice <= 0) {
      setToast({ type: 'error', message: 'Harga harus lebih dari 0.' });
      return;
    }
    if (!Number.isInteger(parsedStock) || parsedStock < 0) {
      setToast({ type: 'error', message: 'Stok awal harus bilangan bulat >= 0.' });
      return;
    }
    if (parsedOrig !== null && (!Number.isFinite(parsedOrig) || parsedOrig <= 0)) {
      setToast({ type: 'error', message: 'Harga coret harus lebih dari 0.' });
      return;
    }

    let specsObj: Record<string, string | number | boolean> = {};
    if (specsMode === 'json') {
      try {
        const parsed = JSON.parse(rawSpecsJson || '{}');
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          setToast({
            type: 'error',
            message: 'Atribut harus berupa objek key-value yang valid (mis. {"origin":"Gayo"}).',
          });
          return;
        }
        specsObj = parsed as Record<string, string | number | boolean>;
      } catch {
        setToast({
          type: 'error',
          message: 'Format objek atribut produk tidak valid.',
        });
        return;
      }
    } else {
      for (const pair of specPairs) {
        const k = pair.key.trim();
        const v = pair.value.trim();
        if (k && v) {
          specsObj[k] = parseSpecValue(v);
        }
      }
    }

    const tags = formTags
      .split(',')
      .map((t) => t.trim())
      .filter(Boolean);

    setCreating(true);
    try {
      const created = await createStoreProduct(scopeContext, {
        seller_id: isExecutive ? formSellerId : undefined,
        sku: formSku.trim() || undefined,
        category: formCategory,
        is_core: formIsCore,
        name: formName.trim(),
        description: formDescription.trim(),
        price: Math.round(parsedPrice),
        original_price: parsedOrig ? Math.round(parsedOrig) : null,
        stock: parsedStock,
        tags,
        specs: specsObj,
      });
      setCreateOpen(false);
      setToast({
        type: 'success',
        message: `Produk ${created.name} berhasil ditambahkan ke ${created.seller_name}.`,
      });
      await loadAll();
    } catch (err) {
      setToast({
        type: 'error',
        message:
          err instanceof Error ? err.message : 'Gagal menambahkan produk baru.',
      });
    } finally {
      setCreating(false);
    }
  };

  if (!allowed) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-[22px] font-semibold tracking-tight text-beesa-ink sm:text-[26px]">
            Pesanan &amp; Stok Cabang
          </h1>
          <p className="mt-1 text-xs text-beesa-muted">
            Pengelolaan pesanan masuk, ketersediaan stok, dan detail katalog Kopibara.
          </p>
        </div>

        <div
          role="status"
          className="flex items-start gap-3 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft p-5 text-xs text-beesa-ink"
        >
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-beesa-amber" strokeWidth={1.6} />
          <div>
            <p className="font-semibold text-beesa-ink">Akses Terbatas untuk Analis Regional</p>
            <p className="mt-1 leading-relaxed text-beesa-muted">
              Peran Analis Regional hanya dapat melihat <strong className="text-beesa-ink">Ringkasan Bisnis</strong> dan{' '}
              <strong className="text-beesa-ink">Tanya Data &amp; Suara</strong>. Hubungi{' '}
              <strong className="text-beesa-ink">Eksekutif</strong> apabila Anda memerlukan hak akses pengelolaan pesanan dan stok cabang.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const stats = summary?.stats;

  return (
    <div className="space-y-6">
      {/* Header & Branch Filter */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[26px]">
          Pesanan &amp; Stok Cabang
        </h1>

        <div className="flex flex-wrap items-center gap-2">
          {isExecutive && (
            <select
              aria-label="Filter Cabang Toko"
              value={execSellerFilter}
              onChange={(e) => setExecSellerFilter(e.target.value)}
              className="rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-2 text-xs font-semibold text-beesa-ink focus:border-beesa-amber focus:outline-none"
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
            onClick={() => void loadAll()}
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

          <button
            type="button"
            onClick={openCreateModal}
            title="Tambah Produk"
            aria-label="Tambah Produk"
            className="inline-flex h-8 w-8 items-center justify-center rounded-full text-beesa-amber transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover"
          >
            <PackagePlus className="h-[19px] w-[19px]" strokeWidth={1.8} />
          </button>
        </div>
      </div>

      {/* Unified 5-Cell Hairline KPI Bar */}
      <div className="grid grid-cols-1 divide-y divide-beesa-border rounded-[2px] border border-beesa-border bg-beesa-surface sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-5">
        <div className="p-4">
          <div className="flex items-center justify-between text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
            <span>Omzet Etalase</span>
            <Store className="h-4 w-4 text-beesa-amber" strokeWidth={1.6} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {stats ? formatIDR(stats.total_omzet) : '...'}
          </p>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
            <span>Pesanan Masuk</span>
            <ClipboardList className="h-4 w-4 text-beesa-slate" strokeWidth={1.6} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {stats ? stats.total_orders : '...'}
          </p>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
            <span>Produk Aktif</span>
            <Box className="h-4 w-4 text-beesa-teal" strokeWidth={1.6} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {stats ? `${stats.active_products} / ${stats.total_products}` : '...'}
          </p>
        </div>

        <div
          className={`p-4 ${
            (stats?.low_stock_products ?? 0) > 0 ? 'bg-beesa-amber-soft' : ''
          }`}
        >
          <div className="flex items-center justify-between text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
            <span>Stok Menipis (&le; 5)</span>
            <AlertTriangle
              className={`h-4 w-4 ${
                (stats?.low_stock_products ?? 0) > 0
                  ? 'text-beesa-amber'
                  : 'text-beesa-muted'
              }`}
              strokeWidth={1.6}
            />
          </div>
          <p
            className={`mt-2.5 text-[22px] font-semibold leading-none tracking-tight tabular-nums ${
              (stats?.low_stock_products ?? 0) > 0
                ? 'text-beesa-amber-hover'
                : 'text-beesa-ink'
            }`}
          >
            {stats ? stats.low_stock_products : '...'}
          </p>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
            <span>Pesan Belum Dibaca</span>
            <MessageSquare className="h-4 w-4 text-beesa-ok" strokeWidth={1.6} />
          </div>
          <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {stats ? `${stats.unread_chats} / ${stats.chat_threads}` : '...'}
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

      {/* Incoming Orders Ledger */}
      <section className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface">
        <div className="flex flex-col gap-3 border-b border-beesa-border px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="text-[18px] font-semibold tracking-tight text-beesa-ink">
              Pesanan Masuk ({ordersTotal})
            </h3>
            <p className="text-xs text-beesa-muted">
              Perbarui status pemenuhan pesanan dan kirim notifikasi WhatsApp otomatis ke pelanggan.
            </p>
          </div>

          <select
            aria-label="Filter Status Pesanan"
            value={orderStatusFilter}
            onChange={(e) => {
              setOrdersOffset(0);
              setOrderStatusFilter(e.target.value as 'ALL' | StoreOrderStatus);
            }}
            className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-2.5 py-1.5 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none"
          >
            {ORDER_STATUS_FILTERS.map((st) => (
              <option key={st.value} value={st.value}>
                {st.label}
              </option>
            ))}
          </select>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="bg-beesa-surface-alt text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
              <tr>
                <th className="border-b border-beesa-border px-4 py-3">Pesanan &amp; Cabang</th>
                <th className="border-b border-beesa-border px-4 py-3">Pelanggan</th>
                <th className="border-b border-beesa-border px-4 py-3">Item</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Total</th>
                <th className="border-b border-beesa-border px-4 py-3">Status &amp; WhatsApp</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Aksi Pemenuhan</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-beesa-border">
              {loadingSummaryOrders && orders.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-beesa-muted">
                    Memuat pesanan cabang...
                  </td>
                </tr>
              ) : orders.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-beesa-muted">
                    Belum ada pesanan masuk pada filter ini.
                  </td>
                </tr>
              ) : (
                orders.map((order) => {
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
                        <div className="mt-0.5 text-[11px] text-beesa-muted">
                          {formatDateTime(order.created_at)}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-xs">
                        <div className="font-semibold text-beesa-ink">
                          {order.buyer_name}
                        </div>
                        <div className="text-[11px] text-beesa-ink tabular-nums">
                          {order.buyer_phone}
                        </div>
                        <div className="mt-0.5 max-w-[220px] text-[11px] text-beesa-muted">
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
                        <div className="text-[11px] text-beesa-muted">
                          {PAYMENT_LABELS[order.payment_method] || order.payment_method}
                        </div>
                      </td>

                      <td className="px-4 py-3">
                        <span
                          className={`inline-block rounded-[2px] px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-[0.04em] ${orderStatusBadgeClass(
                            order.order_status
                          )}`}
                        >
                          {ORDER_STATUS_LABELS[order.order_status] || order.order_status}
                        </span>
                        {order.shipment && (
                          <div className="mt-1.5 rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-2 py-1.5 text-[11px]">
                            <div className="font-semibold text-beesa-ink">
                              {order.shipment.courier_name} ·{' '}
                              <span className="font-mono text-[10.5px] text-beesa-amber-hover">
                                {order.shipment.tracking_number}
                              </span>
                            </div>
                            <div className="mt-0.5 text-[10.5px] font-medium text-beesa-muted">
                              {SHIPPING_STATUS_LABELS[order.shipment.current_status] ||
                                order.shipment.current_status}
                              {order.shipment.events && order.shipment.events.length > 0 && (
                                <span>
                                  {' — '}
                                  {order.shipment.events[order.shipment.events.length - 1].location}
                                </span>
                              )}
                            </div>
                          </div>
                        )}
                        <div className="mt-1.5 flex items-center gap-1 text-[11px] text-beesa-muted">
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
                                className={`rounded-[2px] border px-2.5 py-1 text-[11px] font-semibold transition ${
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
              Menampilkan {ordersOffset + 1}&ndash;{Math.min(ordersOffset + orders.length, ordersTotal)} dari{' '}
              <strong className="text-beesa-ink">{ordersTotal}</strong> pesanan
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={ordersOffset === 0 || loadingSummaryOrders}
                onClick={() => setOrdersOffset((prev) => Math.max(0, prev - ORDER_PAGE_SIZE))}
                className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                <span>Sebelumnya</span>
              </button>
              <button
                type="button"
                disabled={ordersOffset + ORDER_PAGE_SIZE >= ordersTotal || loadingSummaryOrders}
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

      {/* Inventory & Catalog Section */}
      <section className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface">
        <div className="flex flex-col gap-3 border-b border-beesa-border px-5 py-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <h3 className="text-[18px] font-semibold tracking-tight text-beesa-ink">
              Inventori Produk ({productsTotal} Sajian)
            </h3>
            <p className="text-xs text-beesa-muted">
              Produk dengan stok &le; 5 unit otomatis ditandai dan dinaikkan ke urutan teratas.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-beesa-muted"
                strokeWidth={1.6}
              />
              <input
                type="text"
                value={productQuery}
                onChange={(e) => setProductQuery(e.target.value)}
                placeholder="Cari nama produk atau detail..."
                aria-label="Cari produk toko"
                className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt py-1.5 pl-8 pr-3 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
              />
            </div>

            <select
              aria-label="Filter Kategori Produk"
              value={productCategory}
              onChange={(e) => {
                setProductsOffset(0);
                setProductCategory(e.target.value);
              }}
              className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-2.5 py-1.5 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none"
            >
              <option value="ALL">Semua Kategori</option>
              {KOPI_BARA_CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead className="bg-beesa-surface-alt text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
              <tr>
                <th className="border-b border-beesa-border px-4 py-3">Produk</th>
                <th className="border-b border-beesa-border px-4 py-3">Cabang &amp; Kategori</th>
                <th className="border-b border-beesa-border px-4 py-3">Atribut Produk</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Harga</th>
                <th className="border-b border-beesa-border px-4 py-3">Edit Stok Cepat</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-beesa-border">
              {loadingProducts && products.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-beesa-muted">
                    Memuat katalog produk...
                  </td>
                </tr>
              ) : products.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-beesa-muted">
                    Tidak ada produk yang cocok dengan filter ini.
                  </td>
                </tr>
              ) : (
                products.map((product) => {
                  const isLowStock = product.stock <= 5;
                  const isBusy = busyProductId === product.id;
                  const specEntries = Object.entries(product.specs || {});
                  return (
                    <tr
                      key={product.id}
                      className={
                        isLowStock
                          ? 'bg-beesa-amber-soft/75 shadow-[inset_3px_0_0_0_#D97706]'
                          : 'hover:bg-beesa-surface-alt/60'
                      }
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-start gap-3">
                          <img
                            src={
                              product.image_url ||
                              productFallbackSvg(product.name, product.category)
                            }
                            alt={product.name}
                            onError={(e) => {
                              e.currentTarget.src = productFallbackSvg(
                                product.name,
                                product.category
                              );
                            }}
                            className="h-11 w-11 shrink-0 rounded-[2px] border border-beesa-border object-cover"
                          />
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`rounded-[2px] px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.04em] ${
                                  product.is_core
                                    ? 'bg-beesa-surface-alt text-beesa-ink'
                                    : 'bg-beesa-teal-soft text-beesa-teal'
                                }`}
                              >
                                {product.is_core ? 'Menu Utama' : 'Alat Seduh'}
                              </span>
                              {isLowStock && (
                                <span className="inline-flex items-center gap-1 rounded-[2px] bg-beesa-amber px-1.5 py-0.5 text-[10px] font-bold uppercase text-white">
                                  Stok Menipis
                                </span>
                              )}
                            </div>
                            <div className="mt-1 font-semibold text-beesa-ink">
                              {product.name}
                            </div>
                            <div className="text-[11px] text-beesa-muted tabular-nums">
                              Terjual: {product.sold_count}
                            </div>
                          </div>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-xs">
                        <div className="font-semibold text-beesa-ink">
                          {product.seller_name}
                        </div>
                        <div className="text-beesa-muted">{product.category}</div>
                      </td>

                      <td className="px-4 py-3">
                        {specEntries.length === 0 ? (
                          <span className="text-xs text-beesa-muted">-</span>
                        ) : (
                          <div className="flex max-w-[260px] flex-wrap gap-1">
                            {specEntries.map(([k, v]) => (
                              <span
                                key={k}
                                className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-1.5 py-0.5 text-[11px] text-beesa-ink"
                              >
                                <span className="font-semibold capitalize text-beesa-muted">
                                  {k.replace(/_/g, ' ')}:
                                </span>{' '}
                                {String(v)}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right text-xs tabular-nums">
                        <div className="font-bold text-beesa-ink">
                          {formatIDR(product.price)}
                        </div>
                        {product.original_price && (
                          <div className="text-[11px] text-beesa-muted line-through">
                            {formatIDR(product.original_price)}
                          </div>
                        )}
                      </td>

                      <td className="whitespace-nowrap px-4 py-3">
                        <div className="flex items-center gap-1.5">
                          <input
                            type="number"
                            min={0}
                            max={100000}
                            aria-label={`Stok ${product.name}`}
                            value={stockDrafts[product.id] ?? String(product.stock)}
                            onChange={(e) =>
                              setStockDrafts((prev) => ({
                                ...prev,
                                [product.id]: e.target.value,
                              }))
                            }
                            className={`w-20 rounded-[2px] border px-2 py-1 text-xs font-semibold tabular-nums focus:outline-none ${
                              isLowStock
                                ? 'border-beesa-amber bg-beesa-surface text-beesa-amber-hover focus:border-beesa-slate-deep'
                                : 'border-beesa-border bg-beesa-surface-alt text-beesa-ink focus:border-beesa-amber'
                            }`}
                          />
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleSaveStock(product)}
                            className="inline-flex items-center gap-1 rounded-[2px] bg-beesa-slate-deep px-2.5 py-1 text-xs font-semibold text-white hover:bg-beesa-slate disabled:opacity-50"
                          >
                            <Save className="h-3 w-3" strokeWidth={1.6} />
                            <span>Simpan</span>
                          </button>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right">
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleToggleProductActive(product)}
                          className={`rounded-[2px] px-2.5 py-1 text-xs font-semibold transition disabled:opacity-50 ${
                            product.is_active
                              ? 'bg-beesa-ok-soft text-beesa-ok hover:opacity-85'
                              : 'bg-beesa-surface-alt text-beesa-muted hover:text-beesa-ink'
                          }`}
                        >
                          {product.is_active ? 'Aktif' : 'Nonaktif'}
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {productsTotal > PRODUCT_PAGE_SIZE && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-beesa-border bg-beesa-surface-alt px-4 py-2.5 text-xs text-beesa-muted">
            <span>
              Menampilkan {productsOffset + 1}&ndash;{Math.min(productsOffset + products.length, productsTotal)} dari{' '}
              <strong className="text-beesa-ink">{productsTotal}</strong> sajian
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={productsOffset === 0 || loadingProducts}
                onClick={() =>
                  setProductsOffset((prev) => Math.max(0, prev - PRODUCT_PAGE_SIZE))
                }
                className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                <span>Sebelumnya</span>
              </button>
              <button
                type="button"
                disabled={productsOffset + PRODUCT_PAGE_SIZE >= productsTotal || loadingProducts}
                onClick={() => setProductsOffset((prev) => prev + PRODUCT_PAGE_SIZE)}
                className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:opacity-40"
              >
                <span>Berikutnya</span>
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </section>

      {/* Modal: + Tambah Produk Baru */}
      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-beesa-slate-deep/70 p-4">
          <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-[2px] border border-beesa-slate bg-beesa-surface p-6">
            <div className="flex items-center justify-between border-b border-beesa-border pb-3">
              <div>
                <h3 className="text-[20px] font-semibold tracking-tight text-beesa-ink">
                  Tambah Produk Baru
                </h3>
                <p className="text-xs text-beesa-muted">
                  Tambahkan menu atau alat seduh baru lengkap dengan detail atribut produk cabang.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                aria-label="Tutup modal produk"
                className="p-1.5 text-beesa-muted hover:text-beesa-ink"
              >
                <X className="h-4 w-4" strokeWidth={1.8} />
              </button>
            </div>

            <form onSubmit={handleCreateProduct} className="mt-4 space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Cabang Kopibara *
                  </label>
                  <select
                    value={formSellerId}
                    disabled={!isExecutive}
                    onChange={(e) => setFormSellerId(e.target.value)}
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink disabled:opacity-60"
                  >
                    {KOPI_BARA_BRANCHES.map((b) => (
                      <option key={b.sellerId} value={b.sellerId}>
                        {b.name} ({b.kota})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Kode Produk (opsional)
                  </label>
                  <input
                    type="text"
                    value={formSku}
                    onChange={(e) => setFormSku(e.target.value)}
                    placeholder="Contoh: MTC"
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Nama Produk *
                  </label>
                  <input
                    type="text"
                    required
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    placeholder="Contoh: Matcha Uji Ceremonial 100g"
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink"
                  />
                </div>

                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Kategori
                  </label>
                  <select
                    value={formCategory}
                    onChange={(e) => setFormCategory(e.target.value)}
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink"
                  >
                    {KOPI_BARA_CATEGORIES.map((cat) => (
                      <option key={cat} value={cat}>
                        {cat}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Harga (IDR) *
                  </label>
                  <input
                    type="number"
                    required
                    min={1}
                    value={formPrice}
                    onChange={(e) => setFormPrice(e.target.value)}
                    placeholder="78000"
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink tabular-nums"
                  />
                </div>

                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Harga Coret (opsional)
                  </label>
                  <input
                    type="number"
                    min={1}
                    value={formOriginalPrice}
                    onChange={(e) => setFormOriginalPrice(e.target.value)}
                    placeholder="90000"
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink tabular-nums"
                  />
                </div>

                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Stok Awal *
                  </label>
                  <input
                    type="number"
                    required
                    min={0}
                    max={100000}
                    value={formStock}
                    onChange={(e) => setFormStock(e.target.value)}
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink tabular-nums"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                  Deskripsi *
                </label>
                <textarea
                  rows={2}
                  required
                  value={formDescription}
                  onChange={(e) => setFormDescription(e.target.value)}
                  placeholder="Deskripsi singkat cita rasa kopi atau spesifikasi alat seduh..."
                  className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink"
                />
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted">
                    Tag Pencarian (pisahkan dengan koma)
                  </label>
                  <input
                    type="text"
                    value={formTags}
                    onChange={(e) => setFormTags(e.target.value)}
                    placeholder="matcha, latte, bahan minuman"
                    className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink"
                  />
                </div>

                <div className="flex items-end pb-2">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-beesa-ink">
                    <input
                      type="checkbox"
                      checked={formIsCore}
                      onChange={(e) => setFormIsCore(e.target.checked)}
                      className="h-3.5 w-3.5 accent-[#D97706]"
                    />
                    <span>Tandai sebagai Menu Utama</span>
                  </label>
                </div>
              </div>

              {/* Atribut Produk Builder */}
              <div className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-beesa-ink">
                    Atribut Produk
                  </span>
                  <div className="inline-flex rounded-[2px] border border-beesa-border bg-beesa-surface p-0.5 text-[11px]">
                    <button
                      type="button"
                      onClick={() => setSpecsMode('pairs')}
                      className={`rounded-[2px] px-2.5 py-1 font-semibold ${
                        specsMode === 'pairs'
                          ? 'bg-beesa-slate-deep text-white'
                          : 'text-beesa-muted'
                      }`}
                    >
                      Pasangan Atribut
                    </button>
                    <button
                      type="button"
                      onClick={() => setSpecsMode('json')}
                      className={`rounded-[2px] px-2.5 py-1 font-semibold ${
                        specsMode === 'json'
                          ? 'bg-beesa-slate-deep text-white'
                          : 'text-beesa-muted'
                      }`}
                    >
                      Format Objek
                    </button>
                  </div>
                </div>

                {specsMode === 'pairs' ? (
                  <div className="mt-3 space-y-2">
                    {specPairs.map((pair) => (
                      <div key={pair.id} className="flex items-center gap-2">
                        <input
                          type="text"
                          value={pair.key}
                          onChange={(e) =>
                            setSpecPairs((prev) =>
                              prev.map((p) =>
                                p.id === pair.id ? { ...p, key: e.target.value } : p
                              )
                            )
                          }
                          placeholder="Label (mis. Asal)"
                          className="w-2/5 rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 py-1.5 text-xs text-beesa-ink"
                        />
                        <input
                          type="text"
                          value={pair.value}
                          onChange={(e) =>
                            setSpecPairs((prev) =>
                              prev.map((p) =>
                                p.id === pair.id ? { ...p, value: e.target.value } : p
                              )
                            )
                          }
                          placeholder="Isi (mis. Uji Kyoto)"
                          className="flex-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 py-1.5 text-xs text-beesa-ink"
                        />
                        <button
                          type="button"
                          aria-label="Hapus atribut produk"
                          onClick={() =>
                            setSpecPairs((prev) =>
                              prev.filter((p) => p.id !== pair.id)
                            )
                          }
                          className="rounded-[2px] p-1.5 text-beesa-muted hover:bg-rose-50 hover:text-rose-700"
                        >
                          <Trash2 className="h-3.5 w-3.5" strokeWidth={1.6} />
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      onClick={() =>
                        setSpecPairs((prev) => [
                          ...prev,
                          { id: `sp-${Date.now()}`, key: '', value: '' },
                        ])
                      }
                      className="inline-flex items-center gap-1 text-xs font-semibold text-beesa-amber-hover hover:underline"
                    >
                      <Plus className="h-3.5 w-3.5" strokeWidth={1.6} />
                      <span>Tambah Atribut</span>
                    </button>
                  </div>
                ) : (
                  <textarea
                    rows={4}
                    value={rawSpecsJson}
                    onChange={(e) => setRawSpecsJson(e.target.value)}
                    className="mt-3 w-full rounded-[2px] border border-beesa-border bg-beesa-surface p-2.5 font-mono text-xs text-beesa-ink"
                  />
                )}
              </div>

              <div className="flex justify-end gap-2 border-t border-beesa-border pt-4">
                <button
                  type="button"
                  onClick={() => setCreateOpen(false)}
                  className="rounded-[2px] border border-beesa-border px-4 py-2 text-xs font-semibold text-beesa-ink hover:border-beesa-slate-deep"
                >
                  Batal
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="inline-flex items-center gap-1.5 rounded-[2px] bg-beesa-amber px-4 py-2 text-xs font-semibold text-white hover:bg-beesa-amber-hover disabled:opacity-50"
                >
                  <Plus className="h-4 w-4" strokeWidth={1.6} />
                  <span>{creating ? 'Menyimpan...' : 'Simpan Produk'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
