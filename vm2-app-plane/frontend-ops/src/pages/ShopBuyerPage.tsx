import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  MessageCircle,
  Minus,
  Plus,
  RefreshCw,
  Trash2,
  X,
} from 'lucide-react';
import { createLatestRequestTracker } from '../hooks/latestRequest';
import {
  classifyOrderCategory,
  countOrdersByCategory,
  filterOrdersByCategory,
  ORDER_CATEGORY_TABS,
  OrderCategoryKey,
  validateCheckoutContact,
} from '../hooks/storefrontOrderHelpers';
import { useDismissableOverlay } from '../hooks/useDismissableOverlay';
import {
  CartItem,
  checkoutCart,
  fetchBuyerOrders,
  fetchProducts,
  formatRupiah,
  logShopEvent,
  productFallbackSvg,
  ShopOrder,
  ShopProduct,
  ShopSeller,
} from '../services/shopApi';

interface ShopBuyerPageProps {
  buyerSessionId: string;
  activeBranch: string;
  activeSeller: ShopSeller | null;
  subTab: 'catalog' | 'orders';
  setSubTab: (tab: 'catalog' | 'orders') => void;
  searchQuery: string;
  searchSubmitSeq: number;
  cart: CartItem[];
  onAddToCart: (product: ShopProduct) => void;
  onUpdateCartQty: (productId: string, delta: number) => void;
  onRemoveFromCart: (productId: string) => void;
  onClearCart: () => void;
  saldoKopiBara: number;
  onTopUpSaldo: () => void;
  onSpendSaldo: (amount: number) => void;
  onOrdersCountChange?: (count: number) => void;
  onOpenChat: (sellerId: string, productId?: string) => void;
  onOpenOrderChat: (order: ShopOrder) => void;
  detailProduct: ShopProduct | null;
  setDetailProduct: (product: ShopProduct | null) => void;
  cartOpen: boolean;
  setCartOpen: (open: boolean) => void;
}

const CITIES = ['Jakarta', 'Bandung', 'Surabaya', 'Medan', 'Makassar'] as const;
const CATEGORIES = [
  'ALL',
  'Kopi & Teh',
  'Bahan Minuman',
  'Siap Minum',
  'Alat Seduh',
] as const;

const PAYMENT_LABELS: Record<ShopOrder['payment_method'], string> = {
  SALDO_KOPIBARA: 'Saldo Belanja',
  QRIS_KOPIBARA: 'QRIS',
  VA_KOPIBARA: 'Virtual Account',
};

const ORDER_STATUS_LABELS: Record<ShopOrder['order_status'], string> = {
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

function formatNotesLine(prod: ShopProduct): string {
  const values = Object.values(prod.specs || {})
    .filter((v) => v !== null && v !== undefined && String(v).trim() !== '')
    .slice(0, 3)
    .map((v) => String(v));
  if (values.length > 0) {
    return values.join(' · ');
  }
  return prod.description;
}

export const ShopBuyerPage: React.FC<ShopBuyerPageProps> = ({
  buyerSessionId,
  activeBranch,
  activeSeller,
  subTab,
  setSubTab,
  searchQuery,
  searchSubmitSeq,
  cart,
  onAddToCart,
  onUpdateCartQty,
  onRemoveFromCart,
  onClearCart,
  saldoKopiBara,
  onTopUpSaldo,
  onSpendSaldo,
  onOrdersCountChange,
  onOpenChat,
  onOpenOrderChat,
  detailProduct,
  setDetailProduct,
  cartOpen,
  setCartOpen,
}) => {
  const [products, setProducts] = useState<ShopProduct[]>([]);
  const [totalProducts, setTotalProducts] = useState(0);
  const [loading, setLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');

  const [selectedCategory, setSelectedCategory] = useState<string>('ALL');
  const [sortBy, setSortBy] = useState('popular');
  const [offset, setOffset] = useState(0);
  const limit = 24;

  const [orders, setOrders] = useState<ShopOrder[]>([]);
  const [orderCategory, setOrderCategory] = useState<OrderCategoryKey>('ALL');
  const [ordersError, setOrdersError] = useState('');
  const [latestReceipt, setLatestReceipt] = useState<ShopOrder | null>(null);

  const [buyerName, setBuyerName] = useState('');
  const [buyerPhone, setBuyerPhone] = useState('');
  const [buyerCity, setBuyerCity] = useState(activeBranch);
  const [buyerAddress, setBuyerAddress] = useState('Jl. Kemang Kopi No. 88');
  const [paymentMethod, setPaymentMethod] = useState<'SALDO_KOPIBARA' | 'QRIS_KOPIBARA' | 'VA_KOPIBARA'>(
    'SALDO_KOPIBARA'
  );
  const [checkingOut, setCheckingOut] = useState(false);
  const [checkoutError, setCheckoutError] = useState('');
  const [checkoutFieldErrors, setCheckoutFieldErrors] = useState<{ name: boolean; phone: boolean }>({
    name: false,
    phone: false,
  });
  const [checkoutNotice, setCheckoutNotice] = useState('');
  const buyerNameInputRef = useRef<HTMLInputElement | null>(null);
  const buyerPhoneInputRef = useRef<HTMLInputElement | null>(null);
  const noticeTimerRef = useRef<number | null>(null);
  const productRequestTrackerRef = useRef(createLatestRequestTracker());

  useEffect(() => {
    const tracker = productRequestTrackerRef.current;
    return () => {
      tracker.invalidate();
      if (noticeTimerRef.current !== null) {
        window.clearTimeout(noticeTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!cartOpen) {
      setCheckoutError('');
      setCheckoutFieldErrors({ name: false, phone: false });
    }
  }, [cartOpen]);

  const showCheckoutNotice = (message: string) => {
    setCheckoutNotice(message);
    if (noticeTimerRef.current !== null) {
      window.clearTimeout(noticeTimerRef.current);
    }
    noticeTimerRef.current = window.setTimeout(() => {
      setCheckoutNotice('');
      noticeTimerRef.current = null;
    }, 3200);
  };

  const { backdropProps: detailBackdropProps } = useDismissableOverlay({
    open: Boolean(detailProduct),
    onClose: () => setDetailProduct(null),
    priority: 40,
  });

  const { backdropProps: cartBackdropProps } = useDismissableOverlay({
    open: cartOpen,
    disabled: checkingOut,
    onClose: () => setCartOpen(false),
    priority: 40,
  });

  const { backdropProps: receiptBackdropProps } = useDismissableOverlay({
    open: Boolean(latestReceipt),
    onClose: () => setLatestReceipt(null),
    priority: 50,
  });

  useEffect(() => {
    setBuyerCity(activeBranch);
  }, [activeBranch]);

  const loadProducts = async (targetOffset = 0) => {
    const requestToken = productRequestTrackerRef.current.next();
    setLoading(true);
    setCatalogError('');
    try {
      const res = await fetchProducts({
        q: searchQuery || undefined,
        category: selectedCategory,
        kota: activeBranch,
        sort: sortBy,
        limit,
        offset: targetOffset,
      });
      if (!productRequestTrackerRef.current.isCurrent(requestToken)) {
        return;
      }
      setProducts(res.items);
      setTotalProducts(res.total);
      setOffset(targetOffset);
    } catch (err) {
      if (!productRequestTrackerRef.current.isCurrent(requestToken)) {
        return;
      }
      setCatalogError(
        err instanceof Error ? err.message : 'Gagal memuat katalog cabang. Silakan coba lagi.'
      );
    } finally {
      if (productRequestTrackerRef.current.isCurrent(requestToken)) {
        setLoading(false);
      }
    }
  };

  const loadOrders = async () => {
    setOrdersError('');
    try {
      const list = await fetchBuyerOrders(buyerSessionId);
      setOrders(list);
      onOrdersCountChange?.(list.length);
    } catch (err) {
      setOrdersError(
        err instanceof Error ? err.message : 'Gagal memuat riwayat pesanan. Silakan muat ulang.'
      );
    }
  };

  useEffect(() => {
    void loadProducts(0);
  }, [activeBranch, selectedCategory, sortBy, searchQuery, searchSubmitSeq]);

  useEffect(() => {
    void loadOrders();
  }, [buyerSessionId]);

  useEffect(() => {
    if (subTab === 'orders') {
      void loadOrders();
    }
  }, [subTab]);

  const cartTotal = useMemo(
    () => cart.reduce((acc, item) => acc + item.product.price * item.qty, 0),
    [cart]
  );

  const orderCounts = useMemo(() => countOrdersByCategory(orders), [orders]);
  const filteredOrders = useMemo(
    () => filterOrdersByCategory(orders, orderCategory),
    [orders, orderCategory]
  );

  const handleCheckout = async (e: React.FormEvent) => {
    e.preventDefault();
    setCheckoutError('');
    if (cart.length === 0) return;

    const contactValidation = validateCheckoutContact(buyerName, buyerPhone);
    if (!contactValidation.ok) {
      setCheckoutFieldErrors({
        name: contactValidation.missingName,
        phone: contactValidation.missingPhone,
      });
      setCheckoutError(contactValidation.error);
      showCheckoutNotice(contactValidation.error);
      (contactValidation.missingName
        ? buyerNameInputRef
        : buyerPhoneInputRef
      ).current?.focus();
      return;
    }
    setCheckoutFieldErrors({ name: false, phone: false });

    if (paymentMethod === 'SALDO_KOPIBARA' && saldoKopiBara < cartTotal) {
      setCheckoutError('Saldo Belanja kurang. Klik "+ Isi Saldo Rp 1.000.000" di halaman utama.');
      return;
    }

    setCheckingOut(true);
    try {
      const order = await checkoutCart({
        buyer_session_id: buyerSessionId,
        buyer_name: contactValidation.trimmedName,
        buyer_phone: contactValidation.trimmedPhone,
        buyer_city: buyerCity,
        buyer_address: buyerAddress,
        payment_method: paymentMethod,
        items: cart.map((c) => ({ product_id: c.product.id, qty: c.qty })),
      });
      if (paymentMethod === 'SALDO_KOPIBARA') {
        onSpendSaldo(cartTotal);
      }
      onClearCart();
      setCartOpen(false);
      setLatestReceipt(order);
      void loadProducts(offset);
      void loadOrders();
    } catch (err) {
      setCheckoutError(err instanceof Error ? err.message : 'Checkout gagal. Coba beberapa saat lagi.');
    } finally {
      setCheckingOut(false);
    }
  };

  const cartBranchLabel = cart[0]?.product.kota || activeBranch;

  return (
    <div>
      {/* Full-Bleed Deep Pine Editorial Hero */}
      <section className="border-b border-bara-mist/20 bg-bara-pine text-bara-oat">
        <div className="mx-auto grid max-w-[1240px] grid-cols-1 items-center gap-10 px-6 py-11 lg:grid-cols-[1.2fr_0.95fr] lg:py-[50px]">
          <div>
            <div className="text-[11px] font-bold uppercase tracking-[0.14em] text-bara-turq">
              ROASTERY · CABANG {activeBranch.toUpperCase()}
            </div>
            <h1 className="mt-3.5 font-display text-[38px] font-semibold leading-[1.03] tracking-[-0.015em] text-bara-linen sm:text-[50px] lg:text-[56px]">
              Seduh Pelan,
              <br />
              Rasa Roastery di Rumah.
            </h1>
            <p className="mt-3.5 max-w-[520px] text-[14.5px] leading-[1.65] text-bara-mist">
              {activeSeller?.tagline
                ? `${activeSeller.tagline}. `
                : 'Biji sangrai mingguan dari roastery Nusantara dengan pengiriman langsung dari cabang pilihan. '}
              Nikmati 8 sajian kopi &amp; bahan minuman andalan bersama 4 perlengkapan seduh pilihan.
            </p>

            <div className="mt-6 flex flex-wrap items-center gap-3.5">
              <a
                href="#katalog-kopi-bara"
                onClick={() => setSubTab('catalog')}
                className="inline-flex items-center justify-center rounded-[2px] bg-bara-caramel px-5 py-2.5 text-xs font-semibold tracking-[0.01em] text-bara-linen transition hover:bg-bara-caramel-hover"
              >
                Jelajahi Katalog
              </a>
              <button
                type="button"
                onClick={() => onOpenChat(activeSeller?.id || 'kopibara-jakarta')}
                className="inline-flex items-center justify-center rounded-[2px] border border-bara-mist/35 bg-transparent px-4 py-2.5 text-xs font-semibold tracking-[0.01em] text-bara-oat transition hover:border-bara-turq hover:bg-white/5"
              >
                Tanya Barista
              </button>
            </div>

            <div className="mt-7 flex flex-wrap items-baseline justify-between gap-3 border-t border-bara-mist/20 pt-4">
              <div>
                <span className="block text-[11px] font-bold uppercase tracking-[0.08em] text-bara-turq">
                  Saldo Belanja Anda
                </span>
                <span className="font-display text-[26px] font-semibold text-bara-linen tabular-nums">
                  {formatRupiah(saldoKopiBara)}
                </span>
              </div>
              <button
                type="button"
                onClick={onTopUpSaldo}
                className="border-b border-bara-turq bg-transparent py-0.5 text-xs font-semibold text-bara-turq transition hover:border-bara-linen hover:text-bara-linen"
              >
                + Isi Saldo Rp 1.000.000
              </button>
            </div>
          </div>

          {/* Studio Diptych + Warm Linen Seal Plate */}
          <div className="grid grid-cols-1 items-stretch gap-3.5 sm:grid-cols-[1.3fr_0.9fr]">
            <div className="relative min-h-[260px] overflow-hidden rounded-[2px] border border-bara-mist/25 bg-bara-oat sm:min-h-[310px]">
              <img
                src="/kopibara/products/kopi-arabika.webp"
                alt="Kopi Arabika 250g"
                className="block h-full w-full object-cover"
              />
              <div className="absolute inset-x-0 bottom-0 flex items-center justify-between border-t border-bara-mist/20 bg-bara-pine-deep/90 px-3 py-2 text-[11.5px] text-bara-linen">
                <span>Kopi Arabika 250g</span>
                <strong className="font-semibold text-bara-turq tabular-nums">Rp 85.000</strong>
              </div>
            </div>

            <div className="grid grid-rows-[1fr_auto] gap-3.5">
              <div className="relative min-h-[195px] overflow-hidden rounded-[2px] border border-bara-mist/25 bg-bara-oat">
                <img
                  src="/kopibara/products/tumbler-kopibara.webp"
                  alt="Tumbler Kopibara Insulated 500ml"
                  className="block h-full w-full object-cover"
                />
                <div className="absolute inset-x-0 bottom-0 flex items-center justify-between border-t border-bara-mist/20 bg-bara-pine-deep/90 px-3 py-2 text-[11.5px] text-bara-linen">
                  <span>Tumbler Insulated</span>
                  <strong className="font-semibold text-bara-turq tabular-nums">Rp 185.000</strong>
                </div>
              </div>

              <div className="flex items-center gap-3 rounded-[2px] border border-bara-mist bg-bara-linen px-3 py-2.5 text-bara-pine">
                <img
                  src="/kopibara/logo.webp"
                  alt="Segel Roastery"
                  className="block h-11 w-auto shrink-0 object-contain"
                />
                <div>
                  <div className="text-xs font-bold text-bara-pine">
                    Slow Brew, Chill Like Capybara
                  </div>
                  <div className="text-[11px] text-bara-taupe">
                    5 Cabang Resmi · Fresh Roast Mingguan
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Hairline Notice Ribbon */}
      <div className="border-b border-bara-rule bg-bara-oat-mid px-6 py-2.5">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center justify-between gap-3 text-xs text-bara-ink">
          {activeBranch === 'Surabaya' ? (
            <span>
              <strong>Info Cabang Surabaya:</strong> Stok Kopi Arabika 250g dan Cold Brew 250ml di
              cabang Surabaya terbatas hari ini.
            </span>
          ) : (
            <span>
              Dikirim langsung dari cabang <strong>{activeBranch}</strong>. Setiap pesanan diproses
              oleh satu cabang pilihan agar pengemasan tetap segar.
            </span>
          )}
        </div>
      </div>

      {/* Main Content Container */}
      <main
        id="katalog-kopi-bara"
        className="mx-auto max-w-[1240px] scroll-mt-32 px-6 pb-24 pt-7 lg:scroll-mt-[76px]"
      >
        {subTab === 'orders' ? (
          <section className="rounded-[2px] border border-bara-rule bg-bara-linen p-5 sm:p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-bara-rule pb-3.5">
              <div>
                <h2 className="font-display text-[26px] font-semibold text-bara-pine">
                  Pesanan Saya
                </h2>
                <p className="mt-1 text-xs text-bara-muted">
                  Riwayat belanja yang terhubung langsung ke cabang resmi Kopibara dan konfirmasi
                  WhatsApp.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void loadOrders()}
                  title="Muat Ulang Pesanan"
                  aria-label="Muat Ulang Pesanan"
                  className="inline-flex h-8 w-8 items-center justify-center rounded-full text-bara-muted transition hover:bg-bara-oat hover:text-bara-pine"
                >
                  <RefreshCw className="h-[18px] w-[18px]" strokeWidth={1.8} />
                </button>
                <button
                  type="button"
                  onClick={() => setSubTab('catalog')}
                  className="rounded-[2px] bg-bara-pine px-3.5 py-2 text-xs font-semibold text-bara-linen transition hover:bg-bara-pine-deep"
                >
                  Kembali ke Katalog
                </button>
              </div>
            </div>

            {ordersError && (
              <div className="mb-4 flex items-center justify-between gap-3 rounded-[2px] border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
                <span className="inline-flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0" strokeWidth={1.6} />
                  {ordersError}
                </span>
                <button
                  type="button"
                  onClick={() => void loadOrders()}
                  className="font-semibold underline"
                >
                  Coba Lagi
                </button>
              </div>
            )}

            {orders.length === 0 ? (
              <div className="border border-bara-rule-soft bg-bara-oat px-6 py-12 text-center text-sm text-bara-muted">
                Belum ada transaksi di sesi ini. Pilih biji kopi, bahan minuman, atau alat seduh
                favorit Anda untuk mulai memesan.
              </div>
            ) : (
              <>
                <div
                  role="tablist"
                  aria-label="Kategori Status Pesanan"
                  className="mb-5 flex flex-wrap items-center gap-5 border-b border-bara-rule pb-3"
                >
                  {ORDER_CATEGORY_TABS.map((tab) => {
                    const isActive = orderCategory === tab.key;
                    const count = orderCounts[tab.key] ?? 0;
                    return (
                      <button
                        key={tab.key}
                        type="button"
                        role="tab"
                        aria-selected={isActive}
                        onClick={() => setOrderCategory(tab.key)}
                        className={`-mb-[13px] inline-flex items-center gap-1.5 border-b-2 pb-3 pt-1 text-[13px] font-semibold transition ${
                          isActive
                            ? 'border-bara-caramel text-bara-pine'
                            : 'border-transparent text-bara-muted hover:text-bara-pine'
                        }`}
                      >
                        <span>{tab.label}</span>
                        <span
                          className={`rounded-full px-1.5 py-0.5 text-[10.5px] font-bold tabular-nums ${
                            isActive
                              ? 'bg-bara-caramel text-bara-linen'
                              : 'bg-bara-oat-mid text-bara-muted'
                          }`}
                        >
                          {count}
                        </span>
                      </button>
                    );
                  })}
                </div>

                {filteredOrders.length === 0 ? (
                  <div className="rounded-[2px] border border-bara-rule-soft bg-bara-oat px-6 py-10 text-center text-xs text-bara-muted">
                    Belum ada pesanan di kategori ini.
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full border-collapse text-[13px]">
                      <thead>
                        <tr className="bg-bara-oat-mid text-left text-[10.5px] font-bold uppercase tracking-[0.08em] text-bara-taupe">
                          <th className="border-b border-bara-rule px-3 py-2.5">No. Pesanan</th>
                          <th className="border-b border-bara-rule px-3 py-2.5">Cabang</th>
                          <th className="border-b border-bara-rule px-3 py-2.5">Detail Item</th>
                          <th className="border-b border-bara-rule px-3 py-2.5">Pembayaran</th>
                          <th className="border-b border-bara-rule px-3 py-2.5">Total</th>
                          <th className="border-b border-bara-rule px-3 py-2.5">Status</th>
                          <th className="border-b border-bara-rule px-3 py-2.5 text-right">Aksi</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredOrders.map((ord) => {
                          const cat = classifyOrderCategory(ord);
                          const badgeStyle =
                            cat === 'BELUM_BAYAR'
                              ? 'bg-bara-caramel-soft text-bara-caramel'
                              : cat === 'DIKEMAS'
                                ? 'bg-bara-turq-soft text-bara-pine'
                                : cat === 'DIKIRIM'
                                  ? 'bg-bara-oat-mid text-bara-pine'
                                  : 'bg-bara-ok-soft text-bara-ok';
                          const statusText =
                            cat === 'BELUM_BAYAR'
                              ? 'Belum Bayar'
                              : ORDER_STATUS_LABELS[ord.order_status] || ord.order_status;

                          return (
                            <tr key={ord.id} className="border-b border-bara-rule-soft">
                              <td className="px-3 py-3 font-semibold text-bara-pine tabular-nums">
                                {ord.id}
                              </td>
                              <td className="px-3 py-3 text-bara-ink">Kopibara {ord.kota}</td>
                              <td className="px-3 py-3 text-bara-ink">
                                {ord.items.map((it) => `${it.qty}× ${it.name}`).join(', ')}
                              </td>
                              <td className="px-3 py-3 text-xs text-bara-muted">
                                {PAYMENT_LABELS[ord.payment_method] || ord.payment_method}
                              </td>
                              <td className="px-3 py-3 font-bold text-bara-caramel tabular-nums">
                                {formatRupiah(ord.total_amount)}
                              </td>
                              <td className="px-3 py-3">
                                <span
                                  className={`inline-block rounded-[2px] px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-[0.04em] ${badgeStyle}`}
                                >
                                  {statusText}
                                </span>
                                {ord.shipment && (
                                  <div className="mt-1.5 rounded-[2px] border border-bara-rule bg-bara-oat px-2 py-1.5 text-[11px]">
                                    <div className="font-semibold text-bara-pine">
                                      {ord.shipment.courier_name} ·{' '}
                                      <span className="font-mono text-[10.5px] text-bara-caramel">
                                        {ord.shipment.tracking_number}
                                      </span>
                                    </div>
                                    <div className="mt-0.5 text-[10.5px] font-medium text-bara-muted">
                                      {SHIPPING_STATUS_LABELS[ord.shipment.current_status] ||
                                        ord.shipment.current_status}
                                    </div>
                                    {ord.shipment.events && ord.shipment.events.length > 0 && (
                                      <ul className="mt-1 space-y-0.5 border-t border-bara-rule-soft pt-1 text-[10.5px] text-bara-ink">
                                        {ord.shipment.events.map((ev, idx) => (
                                          <li key={`${ord.id}-ev-${ev.status}-${idx}`}>
                                            <span className="font-semibold">
                                              {SHIPPING_STATUS_LABELS[ev.status] || ev.status}
                                            </span>
                                            {ev.location ? ` · ${ev.location}` : ''}
                                          </li>
                                        ))}
                                      </ul>
                                    )}
                                  </div>
                                )}
                              </td>
                              <td className="px-3 py-3 text-right">
                                <button
                                  type="button"
                                  onClick={() => onOpenOrderChat(ord)}
                                  className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-[2px] border border-bara-pine bg-bara-oat px-2.5 py-1.5 text-xs font-semibold text-bara-pine transition hover:bg-bara-pine hover:text-bara-linen"
                                >
                                  <MessageCircle className="h-3.5 w-3.5" strokeWidth={1.7} />
                                  <span>Tanya Barista</span>
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </section>
        ) : (
          <section>
            {/* Unboxed Editorial Filter Strip */}
            <div className="mb-7 flex flex-wrap items-center justify-between gap-4 border-b border-bara-rule pb-3">
              <div className="flex flex-wrap gap-5">
                {CATEGORIES.map((cat) => {
                  const isActive = selectedCategory === cat;
                  return (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setSelectedCategory(cat)}
                      className={`-mb-[13px] border-b-2 pb-3 pt-1.5 text-[13px] font-semibold transition ${
                        isActive
                          ? 'border-bara-caramel text-bara-pine'
                          : 'border-transparent text-bara-muted hover:text-bara-pine'
                      }`}
                    >
                      {cat === 'ALL' ? 'Semua' : cat}
                    </button>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center gap-4">
                <select
                  aria-label="Urutkan Produk"
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value)}
                  className="rounded-[2px] border border-bara-rule bg-bara-linen px-2.5 py-1.5 text-xs font-medium text-bara-ink focus:border-bara-pine focus:outline-none"
                >
                  <option value="popular">Urutkan: Terpopuler</option>
                  <option value="price_asc">Harga Terendah</option>
                  <option value="price_desc">Harga Tertinggi</option>
                  <option value="newest">Terbaru</option>
                </select>
              </div>
            </div>

            {catalogError && (
              <div className="mb-6 flex items-center justify-between gap-3 rounded-[2px] border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-800">
                <span className="inline-flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0" strokeWidth={1.6} />
                  {catalogError}
                </span>
                <button
                  type="button"
                  onClick={() => void loadProducts(offset)}
                  className="font-semibold underline"
                >
                  Coba Lagi
                </button>
              </div>
            )}

            {/* Product Gallery Grid on Warm Oat Canvas (Zero Outer Card Boxes) */}
            {loading ? (
              <div className="grid grid-cols-1 gap-x-6 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
                {Array.from({ length: 8 }).map((_, i) => (
                  <div key={i} className="space-y-3">
                    <div className="aspect-square w-full animate-pulse rounded-[2px] bg-bara-oat-mid" />
                    <div className="h-3 w-24 animate-pulse bg-bara-oat-mid" />
                    <div className="h-5 w-44 animate-pulse bg-bara-oat-mid" />
                  </div>
                ))}
              </div>
            ) : products.length === 0 ? (
              <div className="rounded-[2px] border border-bara-rule bg-bara-linen px-6 py-12 text-center text-sm text-bara-muted">
                Tidak ada sajian yang cocok dengan pencarian Anda di cabang {activeBranch}.
              </div>
            ) : (
              <>
                <div className="grid grid-cols-1 gap-x-6 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
                  {products.map((prod) => (
                    <article key={prod.id} className="group flex flex-col">
                      <div
                        role="button"
                        tabIndex={0}
                        onClick={() => {
                          setDetailProduct(prod);
                          logShopEvent({
                            event_type: 'view',
                            buyer_session_id: buyerSessionId,
                            product_id: prod.id,
                            seller_id: prod.seller_id,
                          });
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            setDetailProduct(prod);
                          }
                        }}
                        className="relative aspect-square w-full cursor-pointer overflow-hidden rounded-[2px] bg-bara-oat-mid"
                      >
                        <img
                          src={prod.image_url || productFallbackSvg(prod.name, prod.category)}
                          alt={prod.name}
                          loading="lazy"
                          onError={(e) => {
                            e.currentTarget.src = productFallbackSvg(prod.name, prod.category);
                          }}
                          className="block h-full w-full object-cover transition duration-300 group-hover:scale-[1.035]"
                        />

                        {prod.stock <= 5 && (
                          <span className="absolute left-2.5 top-2.5 rounded-[2px] bg-bara-caramel px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-[0.04em] text-bara-linen">
                            {prod.stock > 0 ? `Stok tersisa ${prod.stock}` : 'Stok habis'}
                          </span>
                        )}

                        <div className="absolute inset-x-0 bottom-0 flex translate-y-full items-center justify-between bg-bara-pine/90 px-3 py-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-bara-linen transition duration-200 group-hover:translate-y-0">
                          <span>Lihat Detail Produk</span>
                          <span className="tabular-nums">Stok {prod.stock}</span>
                        </div>
                      </div>

                      <div className="flex flex-1 flex-col pt-3">
                        <div className="text-[10.5px] font-bold uppercase tracking-[0.08em] text-bara-taupe">
                          {prod.category} · {prod.is_core ? 'Menu Utama' : 'Alat Seduh'}
                        </div>

                        <h3
                          onClick={() => setDetailProduct(prod)}
                          className="mt-1 cursor-pointer font-display text-[21px] font-semibold leading-[1.18] tracking-[-0.015em] text-bara-pine transition hover:text-bara-caramel"
                        >
                          {prod.name}
                        </h3>

                        <p className="mb-3 mt-1 line-clamp-1 text-xs leading-snug text-bara-muted">
                          {formatNotesLine(prod)}
                        </p>

                        <div className="mt-auto flex items-center justify-between gap-2.5 border-t border-bara-rule-soft pt-2.5">
                          <div className="flex items-baseline gap-2">
                            <strong className="text-[15px] font-bold text-bara-pine tabular-nums">
                              {formatRupiah(prod.price)}
                            </strong>
                            {prod.original_price && prod.original_price > prod.price && (
                              <span className="text-[11px] text-bara-muted line-through tabular-nums">
                                {formatRupiah(prod.original_price)}
                              </span>
                            )}
                          </div>
                          <button
                            type="button"
                            disabled={prod.stock <= 0}
                            onClick={() => onAddToCart(prod)}
                            className="rounded-[2px] border border-bara-pine bg-transparent px-3 py-1.5 text-xs font-semibold text-bara-pine transition hover:border-bara-caramel hover:bg-bara-caramel hover:text-bara-linen disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            {prod.stock > 0 ? '+ Keranjang' : 'Habis'}
                          </button>
                        </div>
                      </div>
                    </article>
                  ))}
                </div>

                {totalProducts > limit && (
                  <div className="mt-8 flex items-center justify-between border-t border-bara-rule pt-4 text-xs text-bara-muted">
                    <span>
                      Menampilkan {offset + 1}–{Math.min(offset + products.length, totalProducts)} dari{' '}
                      <strong className="text-bara-pine">{totalProducts}</strong> sajian Kopibara{' '}
                      {activeBranch}
                    </span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={offset === 0}
                        onClick={() => void loadProducts(Math.max(0, offset - limit))}
                        className="rounded-[2px] border border-bara-rule bg-bara-linen px-3 py-1.5 font-semibold text-bara-ink hover:border-bara-pine disabled:opacity-40"
                      >
                        Sebelumnya
                      </button>
                      <button
                        type="button"
                        disabled={offset + limit >= totalProducts}
                        onClick={() => void loadProducts(offset + limit)}
                        className="rounded-[2px] border border-bara-rule bg-bara-linen px-3 py-1.5 font-semibold text-bara-ink hover:border-bara-pine disabled:opacity-40"
                      >
                        Berikutnya
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </section>
        )}
      </main>

      {/* Product Detail Modal */}
      {detailProduct && (
        <div
          {...detailBackdropProps}
          className="fixed inset-0 z-40 flex items-center justify-center bg-bara-pine-night/60 p-4"
        >
          <div className="max-h-[90vh] w-full max-w-[720px] overflow-y-auto rounded-[2px] border border-bara-pine bg-bara-linen p-6">
            <div className="grid grid-cols-1 items-start gap-6 sm:grid-cols-[260px_1fr]">
              <img
                src={
                  detailProduct.image_url ||
                  productFallbackSvg(detailProduct.name, detailProduct.category)
                }
                alt={detailProduct.name}
                onError={(e) => {
                  e.currentTarget.src = productFallbackSvg(
                    detailProduct.name,
                    detailProduct.category
                  );
                }}
                className="aspect-square w-full rounded-[2px] border border-bara-rule object-cover"
              />

              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10.5px] font-bold uppercase tracking-[0.08em] text-bara-taupe">
                    {detailProduct.category} · {detailProduct.is_core ? 'Menu Utama' : 'Alat Seduh'}
                  </span>
                  <button
                    type="button"
                    aria-label="Tutup detail"
                    onClick={() => setDetailProduct(null)}
                    className="p-1 text-bara-muted hover:text-bara-pine"
                  >
                    <X className="h-4 w-4" strokeWidth={1.8} />
                  </button>
                </div>

                <h2 className="mt-2 font-display text-[28px] font-semibold leading-tight text-bara-pine">
                  {detailProduct.name}
                </h2>
                <div className="mb-3 mt-1 text-lg font-bold text-bara-caramel tabular-nums">
                  {formatRupiah(detailProduct.price)}
                </div>
                <p className="mb-4 text-xs leading-relaxed text-bara-muted">
                  {detailProduct.description}
                </p>

                {Object.keys(detailProduct.specs || {}).length > 0 && (
                  <div className="mb-4 overflow-hidden rounded-[2px] border border-bara-rule">
                    <table className="w-full border-collapse text-xs">
                      <thead>
                        <tr className="bg-bara-oat-mid text-left text-[10.5px] font-bold uppercase tracking-[0.08em] text-bara-taupe">
                          <th colSpan={2} className="border-b border-bara-rule px-3 py-2">
                            Profil &amp; Detail Produk
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(detailProduct.specs || {}).map(([k, v]) => (
                          <tr key={k} className="border-b border-bara-rule-soft last:border-b-0">
                            <td className="w-[40%] px-3 py-2 font-semibold capitalize text-bara-muted">
                              {k.replace(/_/g, ' ')}
                            </td>
                            <td className="px-3 py-2 font-semibold text-bara-pine">{String(v)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span
                    className={`text-xs font-semibold ${
                      detailProduct.stock <= 5 ? 'text-bara-caramel' : 'text-bara-pine'
                    }`}
                  >
                    Stok cabang {detailProduct.kota}: {detailProduct.stock} unit
                  </span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        onOpenChat(detailProduct.seller_id, detailProduct.id);
                        setDetailProduct(null);
                      }}
                      className="rounded-[2px] border border-bara-rule px-3.5 py-2 text-xs font-semibold text-bara-ink hover:border-bara-pine"
                    >
                      Tanya Barista
                    </button>
                    <button
                      type="button"
                      disabled={detailProduct.stock <= 0}
                      onClick={() => {
                        onAddToCart(detailProduct);
                        setDetailProduct(null);
                      }}
                      className="rounded-[2px] bg-bara-caramel px-4 py-2 text-xs font-semibold text-bara-linen hover:bg-bara-caramel-hover disabled:opacity-40"
                    >
                      {detailProduct.stock > 0 ? '+ Tambah ke Keranjang' : 'Stok Habis'}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Cart & Checkout Drawer */}
      {cartOpen && (
        <div
          {...cartBackdropProps}
          className="fixed inset-0 z-40 flex justify-end bg-bara-pine-night/60"
        >
          <div className="flex h-full w-full max-w-[440px] flex-col border-l border-bara-pine bg-bara-linen">
            <div className="flex items-center justify-between border-b border-bara-mist/20 bg-bara-pine px-5 py-4 text-bara-linen">
              <div>
                <h2 className="font-display text-[22px] font-semibold leading-tight">
                  Keranjang Belanja
                </h2>
                <p className="mt-0.5 text-[11.5px] text-bara-turq">
                  Cabang pengirim: Kopibara {cartBranchLabel} · 1 cabang per transaksi
                </p>
              </div>
              <button
                type="button"
                aria-label="Tutup keranjang"
                onClick={() => setCartOpen(false)}
                className="p-1 text-bara-mist hover:text-bara-linen"
              >
                <X className="h-4 w-4" strokeWidth={1.8} />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
              {cart.length === 0 ? (
                <div className="px-4 py-14 text-center text-xs text-bara-muted">
                  Keranjang masih kosong. Pilih biji kopi, bahan minuman, atau alat seduh favorit
                  Anda di cabang {activeBranch}.
                </div>
              ) : (
                <>
                  <div className="space-y-3">
                    {cart.map(({ product, qty }) => (
                      <div
                        key={product.id}
                        className="flex items-center gap-3 border-b border-bara-rule-soft pb-3"
                      >
                        <img
                          src={product.image_url || productFallbackSvg(product.name, product.category)}
                          alt={product.name}
                          onError={(e) => {
                            e.currentTarget.src = productFallbackSvg(
                              product.name,
                              product.category
                            );
                          }}
                          className="h-14 w-14 shrink-0 rounded-[2px] border border-bara-rule object-cover"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-xs font-bold text-bara-pine">
                            {product.name}
                          </div>
                          <div className="mt-0.5 text-xs font-semibold text-bara-caramel tabular-nums">
                            {formatRupiah(product.price)} × {qty}
                          </div>
                        </div>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => onUpdateCartQty(product.id, -1)}
                            className="rounded-[2px] border border-bara-rule p-1 text-bara-ink hover:border-bara-pine"
                          >
                            <Minus className="h-3 w-3" strokeWidth={1.7} />
                          </button>
                          <span className="w-6 text-center text-xs font-bold text-bara-pine tabular-nums">
                            {qty}
                          </span>
                          <button
                            type="button"
                            onClick={() => onUpdateCartQty(product.id, 1)}
                            className="rounded-[2px] border border-bara-rule p-1 text-bara-ink hover:border-bara-pine"
                          >
                            <Plus className="h-3 w-3" strokeWidth={1.7} />
                          </button>
                          <button
                            type="button"
                            onClick={() => onRemoveFromCart(product.id)}
                            className="ml-1 rounded-[2px] p-1 text-bara-muted hover:text-rose-700"
                          >
                            <Trash2 className="h-3.5 w-3.5" strokeWidth={1.6} />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>

                  <form
                    id="checkout-form"
                    noValidate
                    onSubmit={handleCheckout}
                    className="space-y-3 border-t border-bara-rule pt-4"
                  >
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label
                          htmlFor="checkout-buyer-name"
                          className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.06em] text-bara-caramel"
                        >
                          Nama Penerima*
                        </label>
                        <input
                          id="checkout-buyer-name"
                          ref={buyerNameInputRef}
                          type="text"
                          required
                          value={buyerName}
                          onChange={(e) => {
                            setBuyerName(e.target.value);
                            if (checkoutFieldErrors.name) {
                              setCheckoutFieldErrors((prev) => ({ ...prev, name: false }));
                            }
                            if (checkoutError) setCheckoutError('');
                          }}
                          placeholder="Masukkan nama penerima"
                          className={`w-full rounded-[2px] border px-3 py-2 text-xs text-bara-ink focus:border-bara-pine focus:outline-none ${
                            checkoutFieldErrors.name
                              ? 'border-rose-500 bg-rose-50/40 ring-1 ring-rose-300'
                              : 'border-bara-caramel/60 bg-bara-linen'
                          }`}
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="checkout-buyer-phone"
                          className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.06em] text-bara-caramel"
                        >
                          No. WhatsApp Penerima*
                        </label>
                        <input
                          id="checkout-buyer-phone"
                          ref={buyerPhoneInputRef}
                          type="tel"
                          required
                          value={buyerPhone}
                          onChange={(e) => {
                            setBuyerPhone(e.target.value);
                            if (checkoutFieldErrors.phone) {
                              setCheckoutFieldErrors((prev) => ({ ...prev, phone: false }));
                            }
                            if (checkoutError) setCheckoutError('');
                          }}
                          placeholder="081234567890"
                          className={`w-full rounded-[2px] border px-3 py-2 text-xs text-bara-ink focus:border-bara-pine focus:outline-none ${
                            checkoutFieldErrors.phone
                              ? 'border-rose-500 bg-rose-50/40 ring-1 ring-rose-300'
                              : 'border-bara-caramel/60 bg-bara-linen'
                          }`}
                        />
                      </div>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.06em] text-bara-taupe">
                          Kota Tujuan
                        </label>
                        <select
                          value={buyerCity}
                          onChange={(e) => setBuyerCity(e.target.value)}
                          className="w-full rounded-[2px] border border-bara-rule bg-bara-oat px-3 py-2 text-xs text-bara-ink focus:border-bara-pine focus:outline-none"
                        >
                          {CITIES.map((c) => (
                            <option key={c} value={c}>
                              {c}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.06em] text-bara-taupe">
                          Metode Pembayaran
                        </label>
                        <select
                          value={paymentMethod}
                          onChange={(e) =>
                            setPaymentMethod(
                              e.target.value as 'SALDO_KOPIBARA' | 'QRIS_KOPIBARA' | 'VA_KOPIBARA'
                            )
                          }
                          className="w-full rounded-[2px] border border-bara-rule bg-bara-oat px-3 py-2 text-xs text-bara-ink focus:border-bara-pine focus:outline-none"
                        >
                          <option value="SALDO_KOPIBARA">Bayar dengan Saldo</option>
                          <option value="QRIS_KOPIBARA">QRIS</option>
                          <option value="VA_KOPIBARA">Virtual Account</option>
                        </select>
                      </div>
                    </div>

                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.06em] text-bara-taupe">
                        Alamat Pengiriman
                      </label>
                      <input
                        type="text"
                        required
                        value={buyerAddress}
                        onChange={(e) => setBuyerAddress(e.target.value)}
                        className="w-full rounded-[2px] border border-bara-rule bg-bara-oat px-3 py-2 text-xs text-bara-ink focus:border-bara-pine focus:outline-none"
                      />
                    </div>

                    {checkoutError && (
                      <div
                        role="alert"
                        className="flex items-start gap-2 rounded-[2px] border border-rose-300 bg-rose-50 px-3 py-2.5 text-xs font-medium text-rose-800"
                      >
                        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.7} />
                        <span>{checkoutError}</span>
                      </div>
                    )}
                  </form>
                </>
              )}
            </div>

            {cart.length > 0 && (
              <div className="space-y-2.5 border-t border-bara-rule bg-bara-oat-mid px-5 py-4">
                <div className="flex justify-between text-xs text-bara-muted">
                  <span>Saldo Belanja</span>
                  <strong className="text-bara-pine tabular-nums">
                    {formatRupiah(saldoKopiBara)}
                  </strong>
                </div>
                <div className="flex justify-between border-t border-bara-rule pt-2.5 text-sm">
                  <span className="font-bold text-bara-pine">Total Pembayaran</span>
                  <strong className="text-bara-caramel tabular-nums">
                    {formatRupiah(cartTotal)}
                  </strong>
                </div>
                <button
                  type="submit"
                  form="checkout-form"
                  disabled={checkingOut}
                  className="w-full rounded-[2px] bg-bara-caramel py-2.5 text-xs font-semibold text-bara-linen transition hover:bg-bara-caramel-hover disabled:opacity-50"
                >
                  {checkingOut
                    ? 'Memproses Pesanan...'
                    : paymentMethod === 'SALDO_KOPIBARA'
                    ? 'Bayar dengan Saldo'
                    : paymentMethod === 'QRIS_KOPIBARA'
                    ? 'Bayar via QRIS'
                    : 'Buat Virtual Account'}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Order Confirmation Receipt Modal */}
      {latestReceipt && (
        <div
          {...receiptBackdropProps}
          className="fixed inset-0 z-50 flex items-center justify-center bg-bara-pine-night/60 p-4"
        >
          <div className="w-full max-w-md rounded-[2px] border border-bara-pine bg-bara-linen p-6">
            <div className="flex flex-col items-center text-center">
              <div className="flex items-center gap-3">
                <img
                  src="/kopibara/logo.webp"
                  alt="Kopibara"
                  className="h-12 w-auto object-contain"
                />
                <CheckCircle2 className="h-7 w-7 text-bara-ok" strokeWidth={1.6} />
              </div>
              <h2 className="mt-3 font-display text-[24px] font-semibold text-bara-pine">
                Pesanan Berhasil Dicatat
              </h2>
              <p className="mt-1 text-xs font-semibold tracking-wide text-bara-caramel tabular-nums">
                {latestReceipt.id}
              </p>
              <div className="mt-2 font-display text-[28px] font-semibold text-bara-pine tabular-nums">
                {formatRupiah(latestReceipt.total_amount)}
              </div>
            </div>

            <div className="mt-4 space-y-2 rounded-[2px] border border-bara-rule bg-bara-oat p-3.5 text-xs">
              <div className="flex justify-between gap-2">
                <span className="text-bara-muted">Cabang Pemrosesan</span>
                <span className="font-semibold text-bara-pine">
                  Kopibara {latestReceipt.kota}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-bara-muted">Nomor WhatsApp</span>
                <span className="font-semibold text-bara-ink tabular-nums">
                  {latestReceipt.buyer_phone}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-bara-muted">Konfirmasi WhatsApp</span>
                <span
                  className={`font-semibold ${
                    latestReceipt.waha_notified ? 'text-bara-ok' : 'text-bara-caramel'
                  }`}
                >
                  {latestReceipt.waha_notified
                    ? 'Terkirim ke WhatsApp penerima'
                    : 'Menunggu pengiriman WhatsApp cabang'}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-bara-muted">Status Pesanan</span>
                <span className="font-semibold text-bara-ok">
                  {latestReceipt.dwh_synced ? 'Diteruskan ke cabang pemrosesan' : 'Dalam antrean cabang'}
                </span>
              </div>
            </div>

            <p className="mt-3 text-center text-[11px] text-bara-muted">
              Simulasi pemesanan Kopibara — tidak ada penarikan dana sungguhan.
            </p>

            <button
              type="button"
              onClick={() => setLatestReceipt(null)}
              className="mt-4 w-full rounded-[2px] bg-bara-pine py-2.5 text-xs font-semibold text-bara-linen transition hover:bg-bara-pine-deep"
            >
              Tutup Struk
            </button>
          </div>
        </div>
      )}

      {checkoutNotice && (
        <div
          role="alert"
          className="fixed bottom-5 left-6 z-50 flex items-center gap-2 rounded-[2px] border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-xs font-semibold text-rose-800 shadow-lg"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.8} />
          <span>{checkoutNotice}</span>
        </div>
      )}
    </div>
  );
};
