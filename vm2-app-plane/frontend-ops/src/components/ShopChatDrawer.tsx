import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Package,
  Plus,
  RefreshCw,
  Send,
  Store,
  X,
} from 'lucide-react';
import {
  resolveAttachmentBranchCity,
  validateRecommendedProductForCart,
} from '../hooks/chatProductHelpers';
import { formatOrderChatDraft } from '../hooks/storefrontOrderHelpers';
import { useDismissableOverlay } from '../hooks/useDismissableOverlay';
import {
  ChatAttachment,
  fetchBuyerChatMessages,
  fetchBuyerChatThreads,
  fetchProductDetail,
  formatRupiah,
  productFallbackSvg,
  sendBuyerChatMessage,
  ShopChatMessage,
  ShopChatThread,
  ShopOrder,
  ShopProduct,
  ShopSeller,
  startChatThread,
} from '../services/shopApi';

interface ShopChatDrawerProps {
  open: boolean;
  onClose: () => void;
  buyerSessionId: string;
  buyerName: string;
  sellers: ShopSeller[];
  activeBranch: string;
  initialSellerId?: string | null;
  initialProductId?: string | null;
  initialOrder?: ShopOrder | null;
  openSeq?: number;
  onAddToCart: (product: ShopProduct) => boolean;
  onInspectProduct: (product: ShopProduct) => void;
  onOpenCart: () => void;
}

export const ShopChatDrawer: React.FC<ShopChatDrawerProps> = ({
  open,
  onClose,
  buyerSessionId,
  buyerName,
  sellers,
  activeBranch,
  initialSellerId,
  initialProductId,
  initialOrder,
  openSeq,
  onAddToCart,
  onInspectProduct,
  onOpenCart,
}) => {
  const [threads, setThreads] = useState<ShopChatThread[]>([]);
  const [activeThread, setActiveThread] = useState<ShopChatThread | null>(null);
  const [messages, setMessages] = useState<ShopChatMessage[]>([]);
  const [draft, setDraft] = useState('');
  const [attachedOrder, setAttachedOrder] = useState<ShopOrder | null>(null);
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState('');
  const [busyProductId, setBusyProductId] = useState<string | null>(null);
  const [cartAddedNotice, setCartAddedNotice] = useState('');
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const { backdropProps } = useDismissableOverlay({
    open,
    onClose,
    priority: 40,
  });

  const loadThreads = async () => {
    try {
      const list = await fetchBuyerChatThreads(buyerSessionId);
      setThreads(list);
      if (!activeThread && list.length > 0 && !initialSellerId) {
        setActiveThread(list[0]);
      }
      setChatError('');
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : 'Gagal memuat daftar percakapan cabang.'
      );
    }
  };

  useEffect(() => {
    if (!open) {
      setCartAddedNotice('');
      return undefined;
    }
    if (initialOrder) {
      const prefill = formatOrderChatDraft(initialOrder);
      setAttachedOrder(initialOrder);
      setDraft(prefill);
      const focusTimer = window.setTimeout(() => {
        composerRef.current?.focus();
        composerRef.current?.setSelectionRange(prefill.length, prefill.length);
      }, 50);
      return () => {
        window.clearTimeout(focusTimer);
      };
    }
    setAttachedOrder(null);
    return undefined;
  }, [open, openSeq, initialOrder]);

  useEffect(() => {
    setCartAddedNotice('');
  }, [activeThread?.id]);

  useEffect(() => {
    if (!open) return;
    const init = async () => {
      if (initialSellerId) {
        try {
          const thr = await startChatThread({
            buyer_session_id: buyerSessionId,
            buyer_name: buyerName || 'Pelanggan Kopibara',
            seller_id: initialSellerId,
            product_id: initialProductId || undefined,
          });
          setActiveThread(thr);
          setChatError('');
        } catch (err) {
          setChatError(
            err instanceof Error ? err.message : 'Gagal membuka percakapan dengan cabang.'
          );
        }
      }
      await loadThreads();
    };
    void init();
  }, [open, initialSellerId, initialProductId, buyerSessionId]);

  useEffect(() => {
    if (!open || !activeThread) return;
    let cancelled = false;
    const loadMsgs = async () => {
      try {
        const msgs = await fetchBuyerChatMessages(activeThread.id, buyerSessionId);
        if (!cancelled) {
          setMessages(msgs);
          setChatError('');
        }
      } catch (err) {
        if (!cancelled) {
          setChatError(err instanceof Error ? err.message : 'Gagal memuat pesan cabang.');
        }
      }
    };
    void loadMsgs();
    const timer = setInterval(() => void loadMsgs(), 4000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [open, activeThread?.id, buyerSessionId]);

  if (!open) return null;

  const handlePickSeller = async (sellerId: string) => {
    if (!sellerId) return;
    setChatError('');
    try {
      const thr = await startChatThread({
        buyer_session_id: buyerSessionId,
        buyer_name: buyerName || 'Pelanggan Kopibara',
        seller_id: sellerId,
      });
      setActiveThread(thr);
      await loadThreads();
    } catch (err) {
      setChatError(err instanceof Error ? err.message : 'Gagal memilih cabang.');
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeThread || !draft.trim() || sending) return;
    setSending(true);
    setChatError('');
    try {
      const created = await sendBuyerChatMessage(activeThread.id, {
        buyer_session_id: buyerSessionId,
        sender_name: buyerName || 'Pelanggan Kopibara',
        text: draft.trim(),
      });
      setMessages((prev) => [...prev, created]);
      setDraft('');
      setAttachedOrder(null);
      void loadThreads();
    } catch (err) {
      setChatError(err instanceof Error ? err.message : 'Pesan gagal dikirim.');
    } finally {
      setSending(false);
    }
  };

  const handleBuyRecommended = async (att: ChatAttachment) => {
    if (!att.product_id || busyProductId) return;
    setBusyProductId(att.product_id);
    setChatError('');
    setCartAddedNotice('');
    try {
      const product = await fetchProductDetail(att.product_id);
      const check = validateRecommendedProductForCart(product);
      if (!check.ok) {
        setChatError(check.error);
        return;
      }
      const addedImmediately = onAddToCart(product);
      if (addedImmediately) {
        setCartAddedNotice(`${product.name} ditambahkan ke keranjang.`);
      }
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : 'Gagal memuat produk rekomendasi.'
      );
    } finally {
      setBusyProductId(null);
    }
  };

  const handleViewRecommended = async (att: ChatAttachment) => {
    if (!att.product_id || busyProductId) return;
    setBusyProductId(att.product_id);
    setChatError('');
    try {
      const product = await fetchProductDetail(att.product_id);
      onInspectProduct(product);
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : 'Gagal membuka detail produk.'
      );
    } finally {
      setBusyProductId(null);
    }
  };

  return (
    <div
      {...backdropProps}
      className="fixed inset-0 z-40 flex justify-end bg-bara-pine-night/60"
    >
      <div className="flex h-full w-full max-w-2xl flex-col border-l border-bara-pine bg-bara-linen">
        <div className="flex items-center justify-between border-b border-bara-mist/20 bg-bara-pine px-5 py-4 text-bara-linen">
          <div>
            <h2 className="font-display text-[22px] font-semibold leading-tight">
              Tanya Barista
            </h2>
            <p className="mt-0.5 text-[11.5px] text-bara-turq">
              Tanya stok sangrai mingguan, status pesanan, atau rekomendasi seduh langsung ke cabang
            </p>
          </div>
          <button
            type="button"
            aria-label="Tutup Tanya Barista"
            onClick={onClose}
            className="p-1 text-bara-mist hover:text-bara-linen"
          >
            <X className="h-4 w-4" strokeWidth={1.8} />
          </button>
        </div>

        {chatError && (
          <div className="flex items-center justify-between border-b border-rose-300 bg-rose-50 px-4 py-2 text-xs text-rose-800">
            <span className="inline-flex items-center gap-2">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" strokeWidth={1.6} />
              {chatError}
            </span>
            <button
              type="button"
              onClick={() => void loadThreads()}
              title="Muat Ulang"
              aria-label="Muat Ulang"
              className="inline-flex h-7 w-7 items-center justify-center rounded-full text-rose-700 transition hover:bg-rose-100 hover:text-rose-900"
            >
              <RefreshCw className="h-4 w-4" strokeWidth={1.8} />
            </button>
          </div>
        )}

        <div className="grid flex-1 grid-cols-1 overflow-hidden sm:grid-cols-3">
          {/* Branch / Thread List */}
          <div className="flex flex-col border-b border-bara-rule bg-bara-oat p-3 sm:border-b-0 sm:border-r">
            <label className="mb-1.5 text-[10.5px] font-bold uppercase tracking-[0.08em] text-bara-taupe">
              Pilih Cabang Barista
            </label>
            <select
              value=""
              onChange={(e) => void handlePickSeller(e.target.value)}
              className="mb-3 rounded-[2px] border border-bara-rule bg-bara-linen px-2.5 py-2 text-xs text-bara-ink focus:border-bara-pine focus:outline-none"
            >
              <option value="">-- Pilih Cabang Kopibara --</option>
              {sellers.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.kota})
                </option>
              ))}
            </select>

            <span className="mb-2 text-[10.5px] font-bold uppercase tracking-[0.08em] text-bara-taupe">
              Percakapan Aktif ({threads.length})
            </span>
            <div className="flex-1 space-y-1.5 overflow-y-auto">
              {threads.map((t) => {
                const isSelected = activeThread?.id === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setActiveThread(t)}
                    className={`w-full rounded-[2px] border p-2.5 text-left transition ${
                      isSelected
                        ? 'border-bara-pine border-l-[3px] border-l-bara-caramel bg-bara-linen'
                        : 'border-bara-rule bg-bara-linen/60 hover:bg-bara-linen'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate text-xs font-semibold text-bara-pine">
                        {t.seller_name}
                      </span>
                      {t.unread_for_buyer > 0 && (
                        <span className="rounded-[2px] bg-bara-caramel px-1.5 py-0.5 text-[10px] font-bold text-bara-linen tabular-nums">
                          {t.unread_for_buyer}
                        </span>
                      )}
                    </div>
                    {t.product_name && (
                      <p className="mt-0.5 truncate text-[10.5px] font-medium text-bara-caramel">
                        {t.product_name}
                      </p>
                    )}
                    <p className="mt-0.5 truncate text-[11px] text-bara-muted">
                      {t.last_message || 'Belum ada pesan'}
                    </p>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Chat Conversation */}
          <div className="flex flex-col overflow-hidden sm:col-span-2">
            {activeThread ? (
              <>
                <div className="flex items-center gap-2 border-b border-bara-rule bg-bara-linen px-4 py-2.5">
                  <Store className="h-4 w-4 text-bara-caramel" strokeWidth={1.6} />
                  <div>
                    <div className="text-xs font-bold text-bara-pine">
                      {activeThread.seller_name}
                    </div>
                    {activeThread.product_name && (
                      <div className="text-[11px] text-bara-muted">
                        Topik: {activeThread.product_name}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex-1 space-y-2.5 overflow-y-auto bg-bara-oat p-4">
                  {messages.length === 0 ? (
                    <p className="py-12 text-center text-xs text-bara-muted">
                      Tulis pesan pertama Anda ke {activeThread.seller_name}. Tim barista cabang
                      siap membantu seputar ketersediaan sangrai maupun pengiriman.
                    </p>
                  ) : (
                    messages.map((m) => {
                      const isBuyer = m.sender_role === 'buyer';
                      return (
                        <div
                          key={m.id}
                          className={`flex ${isBuyer ? 'justify-end' : 'justify-start'}`}
                        >
                          <div
                            className={`max-w-[82%] rounded-[2px] border px-3.5 py-2.5 text-xs leading-relaxed ${
                              isBuyer
                                ? 'border-bara-pine bg-bara-pine text-bara-linen'
                                : 'border-bara-rule bg-bara-linen text-bara-ink'
                            }`}
                          >
                            <div className="mb-1 text-[10px] font-semibold opacity-75">
                              {m.sender_name}
                            </div>
                            {m.text && <div className="whitespace-pre-wrap">{m.text}</div>}
                            {Array.isArray(m.attachments) && m.attachments.length > 0 && (
                              <div className={`${m.text ? 'mt-2' : ''} space-y-1.5`}>
                                {m.attachments.map((att, idx) => {
                                  if (att.type === 'product') {
                                    const branchCity = resolveAttachmentBranchCity(
                                      att,
                                      sellers,
                                      activeBranch
                                    );
                                    const isDifferentBranch =
                                      branchCity.toLowerCase() !== activeBranch.toLowerCase();
                                    const isOutOfStock =
                                      typeof att.stock === 'number' && att.stock <= 0;
                                    const canInteract = Boolean(att.product_id);
                                    const isBusy = Boolean(
                                      att.product_id && busyProductId === att.product_id
                                    );

                                    return (
                                      <div
                                        key={`${m.id}-att-${idx}`}
                                        className="flex items-center justify-between gap-2.5 rounded-[2px] border border-bara-rule bg-bara-linen p-2 text-bara-ink"
                                      >
                                        <button
                                          type="button"
                                          disabled={!canInteract || isBusy}
                                          onClick={() => void handleViewRecommended(att)}
                                          title={
                                            canInteract
                                              ? 'Lihat detail produk'
                                              : 'Produk rekomendasi'
                                          }
                                          className="group flex min-w-0 flex-1 items-center gap-2.5 text-left focus:outline-none disabled:cursor-default"
                                        >
                                          <img
                                            src={
                                              att.image_url ||
                                              productFallbackSvg(
                                                att.name || 'Kopibara',
                                                att.category || 'Kopi'
                                              )
                                            }
                                            alt={att.name || 'Produk Etalase'}
                                            onError={(e) => {
                                              e.currentTarget.src = productFallbackSvg(
                                                att.name || 'Kopibara',
                                                att.category || 'Kopi'
                                              );
                                            }}
                                            className="h-10 w-10 shrink-0 rounded-[2px] border border-bara-rule object-cover"
                                          />
                                          <div className="min-w-0 flex-1">
                                            <div className="flex flex-wrap items-center gap-1">
                                              {att.seller_name && (
                                                <span className="inline-block rounded-[2px] bg-bara-oat px-1.5 py-0.5 text-[9.5px] font-bold uppercase text-bara-caramel">
                                                  {att.seller_name}
                                                </span>
                                              )}
                                              {isDifferentBranch && (
                                                <span className="inline-block rounded-[2px] bg-bara-oat-mid px-1.5 py-0.5 text-[9.5px] font-semibold text-bara-pine">
                                                  Cabang Lain
                                                </span>
                                              )}
                                            </div>
                                            <p className="mt-0.5 truncate text-xs font-bold text-bara-pine transition group-hover:text-bara-caramel">
                                              {att.name || 'Produk Etalase'}
                                            </p>
                                            <div className="mt-0.5 flex items-center gap-2 text-[11px]">
                                              {typeof att.price === 'number' && (
                                                <span className="font-semibold text-bara-caramel tabular-nums">
                                                  {formatRupiah(att.price)}
                                                </span>
                                              )}
                                              {typeof att.stock === 'number' && (
                                                <span className="text-bara-muted tabular-nums">
                                                  Stok: {att.stock}
                                                </span>
                                              )}
                                            </div>
                                          </div>
                                        </button>
                                        <button
                                          type="button"
                                          disabled={!canInteract || isOutOfStock || isBusy}
                                          onClick={() => void handleBuyRecommended(att)}
                                          className="inline-flex shrink-0 items-center gap-1 rounded-[2px] bg-bara-caramel px-2.5 py-1.5 text-[11px] font-semibold text-bara-linen transition hover:bg-bara-caramel-hover disabled:cursor-not-allowed disabled:opacity-45"
                                        >
                                          <Plus className="h-3 w-3" strokeWidth={1.8} />
                                          <span>
                                            {isBusy ? '...' : isOutOfStock ? 'Habis' : 'Beli'}
                                          </span>
                                        </button>
                                      </div>
                                    );
                                  }
                                  return (
                                    <div
                                      key={`${m.id}-att-${idx}`}
                                      className="flex items-center gap-1.5 rounded-[2px] border border-bara-rule bg-bara-oat px-2 py-1 text-[11px] text-bara-ink"
                                    >
                                      <Package className="h-3.5 w-3.5 text-bara-caramel" strokeWidth={1.7} />
                                      <span className="truncate font-medium">
                                        {att.name || 'Lampiran'}
                                      </span>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>

                {cartAddedNotice && (
                  <div className="flex items-center justify-between gap-2 border-t border-bara-rule bg-bara-ok-soft px-3 py-2 text-xs text-bara-ok">
                    <span className="inline-flex min-w-0 items-center gap-1.5 font-semibold">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" strokeWidth={1.8} />
                      <span className="truncate">{cartAddedNotice}</span>
                    </span>
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        onClick={onOpenCart}
                        className="rounded-[2px] bg-bara-pine px-2.5 py-1 text-[11px] font-semibold text-bara-linen transition hover:bg-bara-pine-deep"
                      >
                        Lihat Keranjang
                      </button>
                      <button
                        type="button"
                        aria-label="Tutup notifikasi keranjang"
                        onClick={() => setCartAddedNotice('')}
                        className="p-0.5 text-bara-ok hover:text-bara-pine"
                      >
                        <X className="h-3.5 w-3.5" strokeWidth={1.8} />
                      </button>
                    </div>
                  </div>
                )}

                {attachedOrder && (
                  <div className="flex items-start justify-between gap-2 border-t border-bara-rule bg-bara-caramel-soft px-3 py-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-bold text-bara-pine">
                        <span className="rounded-[2px] bg-bara-caramel px-1.5 py-0.5 text-[9.5px] uppercase tracking-[0.05em] text-bara-linen">
                          Pesanan Terlampir
                        </span>
                        <span className="tabular-nums">#{attachedOrder.id}</span>
                      </div>
                      <p className="mt-0.5 truncate text-[11px] text-bara-muted">
                        {attachedOrder.items.map((it) => `${it.qty}× ${it.name}`).join(', ')} ·{' '}
                        {formatRupiah(attachedOrder.total_amount)}
                      </p>
                    </div>
                    <button
                      type="button"
                      aria-label="Lepas konteks pesanan"
                      onClick={() => setAttachedOrder(null)}
                      className="shrink-0 p-0.5 text-bara-muted hover:text-bara-pine"
                    >
                      <X className="h-3.5 w-3.5" strokeWidth={1.8} />
                    </button>
                  </div>
                )}

                <form
                  onSubmit={handleSend}
                  className="flex items-end gap-2 border-t border-bara-rule bg-bara-linen p-3"
                >
                  <textarea
                    ref={composerRef}
                    rows={2}
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        void handleSend(e);
                      }
                    }}
                    placeholder="Tanyakan stok sangrai, status pesanan, atau pengiriman..."
                    className="flex-1 resize-none rounded-[2px] border border-bara-rule bg-bara-oat px-3 py-2 text-xs leading-relaxed text-bara-ink focus:border-bara-pine focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={sending || !draft.trim()}
                    className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-[2px] bg-bara-caramel px-3.5 text-xs font-semibold text-bara-linen transition hover:bg-bara-caramel-hover disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" strokeWidth={1.6} />
                    <span>Kirim</span>
                  </button>
                </form>
              </>
            ) : (
              <div className="flex flex-1 items-center justify-center p-6 text-center text-xs text-bara-muted">
                Pilih salah satu cabang Kopibara di sebelah kiri untuk mulai percakapan.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
