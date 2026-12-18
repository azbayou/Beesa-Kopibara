import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ClipboardList,
  MessageCircle,
  Search,
  ShoppingCart,
  X,
} from 'lucide-react';
import { useDismissableOverlay } from '../hooks/useDismissableOverlay';
import {
  CartItem,
  fetchSellers,
  getBuyerSessionId,
  getSaldoKopiBara,
  logShopEvent,
  setSaldoKopiBara,
  ShopOrder,
  ShopProduct,
  ShopSeller,
} from '../services/shopApi';
import { ShopBuyerPage } from './ShopBuyerPage';
import { ShopChatDrawer } from '../components/ShopChatDrawer';
import { ShopAiChatbot } from '../components/ShopAiChatbot';

const BRANCH_CITIES = ['Jakarta', 'Bandung', 'Surabaya', 'Medan', 'Makassar'] as const;

interface PendingBranchAction {
  targetBranch: string;
  pendingProduct?: ShopProduct;
}

export const KopibaraStorefrontApp: React.FC = () => {
  const [sellers, setSellers] = useState<ShopSeller[]>([]);
  const [activeBranch, setActiveBranch] = useState<string>('Jakarta');
  const [subTab, setSubTab] = useState<'catalog' | 'orders'>('catalog');
  const [ordersCount, setOrdersCount] = useState<number>(0);

  const [buyerSessionId] = useState<string>(() => getBuyerSessionId());
  const [saldoKopiBara, setSaldoState] = useState<number>(() => getSaldoKopiBara());
  const [cart, setCart] = useState<CartItem[]>([]);
  const [cartOpen, setCartOpen] = useState(false);
  const [detailProduct, setDetailProduct] = useState<ShopProduct | null>(null);

  const [chatOpen, setChatOpen] = useState(false);
  const [chatSellerId, setChatSellerId] = useState<string | null>(null);
  const [chatProductId, setChatProductId] = useState<string | null>(null);
  const [chatOrder, setChatOrder] = useState<ShopOrder | null>(null);
  const [chatOpenSeq, setChatOpenSeq] = useState<number>(0);
  const [pendingSwitch, setPendingSwitch] = useState<PendingBranchAction | null>(null);

  const [searchInput, setSearchInput] = useState<string>('');
  const [submittedSearchQ, setSubmittedSearchQ] = useState<string>('');
  const [searchSubmitSeq, setSearchSubmitSeq] = useState<number>(0);

  const { backdropProps: pendingSwitchBackdropProps } = useDismissableOverlay({
    open: Boolean(pendingSwitch),
    onClose: () => setPendingSwitch(null),
    priority: 50,
  });

  useEffect(() => {
    document.title = 'Kopibara — Roastery & Alat Seduh';
    document.documentElement.style.backgroundColor = '#F6F3EC';
    document.documentElement.style.color = '#17272B';
    let iconLink = document.querySelector<HTMLLinkElement>("link[rel='icon']");
    if (!iconLink) {
      iconLink = document.createElement('link');
      iconLink.rel = 'icon';
      document.head.appendChild(iconLink);
    }
    iconLink.type = 'image/webp';
    iconLink.href = '/kopibara/favicon.webp';
  }, []);

  useEffect(() => {
    void fetchSellers()
      .then(setSellers)
      .catch(() => {});
  }, []);

  const activeSeller = useMemo(
    () => sellers.find((s) => s.kota.toLowerCase() === activeBranch.toLowerCase()) || null,
    [sellers, activeBranch]
  );

  const totalCartItems = cart.reduce((acc, item) => acc + item.qty, 0);
  const cartBranch = cart[0]?.product.kota ?? null;

  const commitAddToCart = (product: ShopProduct, resetCart: boolean) => {
    setCart((prev) => {
      const base = resetCart ? [] : prev;
      const idx = base.findIndex((i) => i.product.id === product.id);
      if (idx >= 0) {
        const next = [...base];
        const nextQty = Math.min(product.stock, next[idx].qty + 1);
        next[idx] = { ...next[idx], qty: nextQty };
        return next;
      }
      return [...base, { product, qty: 1 }];
    });
    logShopEvent({
      event_type: 'add_to_cart',
      buyer_session_id: buyerSessionId,
      product_id: product.id,
      seller_id: product.seller_id,
    });
  };

  const handleSelectBranch = (nextBranch: string) => {
    if (nextBranch === activeBranch) return;
    if (cart.length > 0 && cartBranch && cartBranch !== nextBranch) {
      setPendingSwitch({ targetBranch: nextBranch });
      return;
    }
    setActiveBranch(nextBranch);
  };

  const handleAddToCart = (product: ShopProduct): boolean => {
    if (product.stock <= 0) return false;
    if (cart.length > 0 && cartBranch && cartBranch !== product.kota) {
      setPendingSwitch({
        targetBranch: product.kota,
        pendingProduct: product,
      });
      return false;
    }
    if (product.kota !== activeBranch) {
      setActiveBranch(product.kota);
    }
    commitAddToCart(product, false);
    return true;
  };

  const handleConfirmBranchSwitch = () => {
    if (!pendingSwitch) return;
    const { targetBranch, pendingProduct } = pendingSwitch;
    setActiveBranch(targetBranch);
    if (pendingProduct) {
      commitAddToCart(pendingProduct, true);
    } else {
      setCart([]);
    }
    setPendingSwitch(null);
  };

  const handleUpdateCartQty = (productId: string, delta: number) => {
    setCart((prev) =>
      prev
        .map((item) => {
          if (item.product.id !== productId) return item;
          const nextQty = Math.min(item.product.stock, item.qty + delta);
          return nextQty > 0 ? { ...item, qty: nextQty } : null;
        })
        .filter((x): x is CartItem => x !== null)
    );
  };

  const handleRemoveFromCart = (productId: string) => {
    setCart((prev) => prev.filter((i) => i.product.id !== productId));
  };

  const handleTopUpSaldo = () => {
    setSaldoState((prev) => setSaldoKopiBara(prev + 1_000_000));
  };

  const handleSpendSaldo = (amount: number) => {
    setSaldoState((prev) => setSaldoKopiBara(prev - amount));
  };

  const handleOpenChat = (sellerId?: string, productId?: string) => {
    const resolvedSellerId = sellerId || activeSeller?.id || null;
    setChatSellerId(resolvedSellerId);
    setChatProductId(productId || null);
    setChatOrder(null);
    setChatOpenSeq((seq) => seq + 1);
    setChatOpen(true);
  };

  const handleOpenOrderChat = (order: ShopOrder) => {
    setChatSellerId(order.seller_id || activeSeller?.id || null);
    setChatProductId(order.items[0]?.product_id || null);
    setChatOrder(order);
    setChatOpenSeq((seq) => seq + 1);
    setChatOpen(true);
  };

  const handleInspectProductFromChat = (product: ShopProduct) => {
    setChatOpen(false);
    setDetailProduct(product);
    logShopEvent({
      event_type: 'view',
      buyer_session_id: buyerSessionId,
      product_id: product.id,
      seller_id: product.seller_id,
    });
  };

  const handleOpenCartFromChat = () => {
    setChatOpen(false);
    setCartOpen(true);
  };

  const handleSearchChange = (nextValue: string) => {
    setSearchInput(nextValue);
    if (nextValue.trim() === '' && submittedSearchQ !== '') {
      setSubmittedSearchQ('');
    }
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = searchInput.trim();
    setSubmittedSearchQ(trimmed);
    setSearchSubmitSeq((seq) => seq + 1);
    if (subTab !== 'catalog') {
      setSubTab('catalog');
    }
    logShopEvent({
      event_type: 'search',
      buyer_session_id: buyerSessionId,
      seller_id: activeSeller?.id,
      metadata: { q: trimmed, kota: activeBranch },
    });
    window.setTimeout(() => {
      document
        .getElementById('katalog-kopi-bara')
        ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 0);
  };

  return (
    <div className="min-h-screen overflow-x-clip bg-bara-oat font-sans text-bara-ink">
      {/* Warm Linen Navbar framing transparent logo directly without duplicate text */}
      <header className="sticky top-0 z-20 border-b border-bara-rule bg-bara-linen text-bara-pine">
        <div className="mx-auto flex min-h-[76px] max-w-[1240px] flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6 lg:h-[76px] lg:flex-nowrap lg:py-0">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-4 sm:flex-nowrap">
            <button
              type="button"
              onClick={() => setSubTab('catalog')}
              aria-label="Beranda Kopibara"
              className="inline-flex shrink-0 items-center bg-transparent p-0 focus:outline-none"
            >
              <img
                src="/kopibara/logo.webp"
                alt="Kopibara"
                className="block h-14 w-auto object-contain"
              />
            </button>

            <form
              onSubmit={handleSearchSubmit}
              className="relative flex w-full max-w-[320px] items-center"
            >
              <input
                type="text"
                enterKeyHint="search"
                aria-label="Cari produk Kopibara"
                value={searchInput}
                onChange={(e) => handleSearchChange(e.target.value)}
                placeholder="Cari biji kopi, sirup, alat..."
                className="h-9 w-full rounded-[2px] border border-bara-rule bg-bara-oat pl-3 pr-16 text-xs text-bara-ink placeholder:text-bara-muted focus:border-bara-pine focus:bg-bara-linen focus:outline-none"
              />
              {searchInput.length > 0 && (
                <button
                  type="button"
                  aria-label="Hapus pencarian"
                  onClick={() => handleSearchChange('')}
                  className="absolute right-8 top-0 inline-flex h-9 w-7 items-center justify-center text-bara-muted transition hover:text-bara-pine"
                >
                  <X className="h-3.5 w-3.5" strokeWidth={1.7} />
                </button>
              )}
              <button
                type="submit"
                aria-label="Cari produk"
                className="absolute right-0 top-0 inline-flex h-9 w-9 items-center justify-center text-bara-pine transition hover:text-bara-caramel"
              >
                <Search className="h-4 w-4" strokeWidth={1.7} />
              </button>
            </form>
          </div>

          <div className="flex w-full max-w-full flex-wrap items-center justify-between gap-2 sm:gap-3.5 lg:w-auto lg:shrink-0 lg:justify-end">
            <div className="flex h-9 items-center gap-1.5 rounded-[2px] border border-bara-rule bg-bara-oat px-2.5">
              <span className="text-[11px] font-semibold text-bara-taupe">Cabang</span>
              <select
                aria-label="Pemilih Cabang Aktif"
                value={activeBranch}
                onChange={(e) => handleSelectBranch(e.target.value)}
                className="cursor-pointer bg-transparent text-xs font-semibold text-bara-pine focus:outline-none"
              >
                {BRANCH_CITIES.map((city) => (
                  <option key={city} value={city}>
                    Kopibara {city}
                  </option>
                ))}
              </select>
            </div>

            <button
              type="button"
              onClick={() => setSubTab('orders')}
              aria-current={subTab === 'orders' ? 'page' : undefined}
              className={`inline-flex h-9 items-center gap-1.5 rounded-[2px] border px-3 text-xs font-semibold transition ${
                subTab === 'orders'
                  ? 'border-bara-pine bg-bara-pine text-bara-linen'
                  : 'border-bara-rule bg-transparent text-bara-ink hover:border-bara-pine hover:bg-bara-pine/5'
              }`}
            >
              <ClipboardList className="h-4 w-4" strokeWidth={1.6} />
              <span>Pesanan Saya{ordersCount > 0 ? ` (${ordersCount})` : ''}</span>
            </button>

            <button
              type="button"
              onClick={() => handleOpenChat()}
              aria-label="Tanya Barista"
              title="Tanya Barista"
              className="group relative inline-flex items-center justify-center bg-transparent p-1 text-bara-pine transition hover:text-bara-caramel focus:outline-none"
            >
              <MessageCircle className="h-[22px] w-[22px]" strokeWidth={1.75} />
              <span className="pointer-events-none absolute -bottom-7 left-0 whitespace-nowrap rounded-[2px] bg-bara-pine-deep px-2 py-0.5 text-[10px] font-semibold text-bara-linen opacity-0 transition group-hover:opacity-100 sm:left-1/2 sm:-translate-x-1/2">
                Tanya Barista
              </span>
            </button>

            <button
              type="button"
              onClick={() => setCartOpen(true)}
              aria-label={`Keranjang (${totalCartItems})`}
              title="Keranjang Belanja"
              className="group relative inline-flex items-center justify-center bg-transparent p-1 text-bara-pine transition hover:text-bara-caramel focus:outline-none"
            >
              <ShoppingCart className="h-[22px] w-[22px]" strokeWidth={1.75} />
              {totalCartItems > 0 && (
                <span className="absolute -right-1.5 -top-1 inline-flex h-[17px] min-w-[17px] items-center justify-center rounded-full bg-bara-caramel px-1 text-[10px] font-bold leading-none text-bara-linen tabular-nums">
                  {totalCartItems}
                </span>
              )}
              <span className="pointer-events-none absolute -bottom-7 right-0 whitespace-nowrap rounded-[2px] bg-bara-pine-deep px-2 py-0.5 text-[10px] font-semibold text-bara-linen opacity-0 transition group-hover:opacity-100">
                Keranjang
              </span>
            </button>
          </div>
        </div>
      </header>

      <ShopBuyerPage
        buyerSessionId={buyerSessionId}
        activeBranch={activeBranch}
        activeSeller={activeSeller}
        subTab={subTab}
        setSubTab={setSubTab}
        searchQuery={submittedSearchQ}
        searchSubmitSeq={searchSubmitSeq}
        cart={cart}
        onAddToCart={handleAddToCart}
        onUpdateCartQty={handleUpdateCartQty}
        onRemoveFromCart={handleRemoveFromCart}
        onClearCart={() => setCart([])}
        saldoKopiBara={saldoKopiBara}
        onTopUpSaldo={handleTopUpSaldo}
        onSpendSaldo={handleSpendSaldo}
        onOrdersCountChange={setOrdersCount}
        onOpenChat={(sellerId, productId) => handleOpenChat(sellerId, productId)}
        onOpenOrderChat={handleOpenOrderChat}
        detailProduct={detailProduct}
        setDetailProduct={setDetailProduct}
        cartOpen={cartOpen}
        setCartOpen={setCartOpen}
      />

      <ShopChatDrawer
        open={chatOpen}
        onClose={() => setChatOpen(false)}
        buyerSessionId={buyerSessionId}
        buyerName="Pelanggan Kopibara"
        sellers={sellers}
        activeBranch={activeBranch}
        initialSellerId={chatSellerId}
        initialProductId={chatProductId}
        initialOrder={chatOrder}
        openSeq={chatOpenSeq}
        onAddToCart={handleAddToCart}
        onInspectProduct={handleInspectProductFromChat}
        onOpenCart={handleOpenCartFromChat}
      />

      <ShopAiChatbot
        buyerSessionId={buyerSessionId}
        activeBranch={activeBranch}
        onAddToCart={handleAddToCart}
      />

      {/* Single-Branch Cart Switch Confirmation Modal */}
      {pendingSwitch && (
        <div
          {...pendingSwitchBackdropProps}
          className="fixed inset-0 z-50 flex items-center justify-center bg-bara-pine-night/60 p-4"
        >
          <div className="w-full max-w-[450px] rounded-[2px] border border-bara-pine bg-bara-linen p-6">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bara-caramel" strokeWidth={1.6} />
              <div>
                <h3 className="font-display text-[23px] font-semibold leading-tight text-bara-pine">
                  Pindah Cabang Pesanan?
                </h3>
                <p className="mt-2 text-xs leading-relaxed text-bara-muted">
                  Satu pesanan hanya dilayani oleh{' '}
                  <strong className="text-bara-ink">1 cabang Kopibara</strong>. Keranjang saat
                  ini berisi {totalCartItems} item dari{' '}
                  <strong className="text-bara-ink">Kopibara {cartBranch}</strong>.
                  {pendingSwitch.pendingProduct
                    ? ` Menambahkan "${pendingSwitch.pendingProduct.name}" dari Kopibara ${pendingSwitch.targetBranch} akan mengganti isi keranjang.`
                    : ` Beralih ke Kopibara ${pendingSwitch.targetBranch} akan mengosongkan keranjang agar pengiriman tetap dari satu cabang.`}
                </p>
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-2.5">
              <button
                type="button"
                onClick={() => setPendingSwitch(null)}
                className="rounded-[2px] border border-bara-rule px-4 py-2 text-xs font-semibold text-bara-ink hover:border-bara-pine"
              >
                Pertahankan Keranjang
              </button>
              <button
                type="button"
                onClick={handleConfirmBranchSwitch}
                className="rounded-[2px] bg-bara-caramel px-4 py-2 text-xs font-semibold text-bara-linen hover:bg-bara-caramel-hover"
              >
                Kosongkan &amp; Pindah
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
