import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  FileText,
  Image as ImageIcon,
  MessageCircle,
  Package,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  Store,
  User,
  X,
} from 'lucide-react';
import {
  canManageStore,
  ChatAttachment,
  fetchStoreChatMessages,
  fetchStoreChatThreads,
  findSellerByBranch,
  formatDateTime,
  formatIDR,
  KOPI_BARA_BRANCHES,
  ScopeContext,
  sendStoreChatMessage,
  ShopChatMessage,
  ShopProduct,
  StoreChatThread,
} from '../services/api';
import { fetchProducts, productFallbackSvg } from '../services/shopApi';

interface CustomerChatPageProps {
  scopeContext: ScopeContext;
}

export const CustomerChatPage: React.FC<CustomerChatPageProps> = ({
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

  const [threads, setThreads] = useState<StoreChatThread[]>([]);
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ShopChatMessage[]>([]);
  const [threadQuery, setThreadQuery] = useState('');

  const [draft, setDraft] = useState('');
  const [stagedAttachments, setStagedAttachments] = useState<ChatAttachment[]>([]);
  const [plusMenuOpen, setPlusMenuOpen] = useState(false);
  const [plusView, setPlusView] = useState<'menu' | 'product'>('menu');
  const [pickerSellerId, setPickerSellerId] = useState<string>(
    KOPI_BARA_BRANCHES[0].sellerId
  );
  const [pickerQuery, setPickerQuery] = useState('');
  const [pickerProducts, setPickerProducts] = useState<ShopProduct[]>([]);
  const [loadingPicker, setLoadingPicker] = useState(false);
  const [pickerError, setPickerError] = useState<string | null>(null);
  const [mediaNotice, setMediaNotice] = useState<string | null>(null);
  const plusContainerRef = useRef<HTMLDivElement | null>(null);

  const [loadingThreads, setLoadingThreads] = useState(false);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const scopeKey = `${scopeContext.scope}:${scopeContext.branchId}:${activeSellerId || 'ALL'}`;
  const lastScopeKeyRef = useRef<string>(scopeKey);
  const threadsReqSeqRef = useRef<number>(0);
  const messagesReqSeqRef = useRef<number>(0);

  useEffect(() => {
    if (!isExecutive) {
      setExecSellerFilter('ALL');
    }
  }, [isExecutive]);

  const loadThreads = useCallback(async () => {
    const reqId = ++threadsReqSeqRef.current;

    if (!allowed) {
      setThreads([]);
      setSelectedThreadId(null);
      setMessages([]);
      setError(null);
      setLoadingThreads(false);
      return;
    }

    setLoadingThreads(true);
    setError(null);
    try {
      const list = await fetchStoreChatThreads(scopeContext, activeSellerId);
      if (reqId !== threadsReqSeqRef.current) return;

      setError(null);
      setThreads(list);
      setSelectedThreadId((prev) => {
        if (prev && list.some((t) => t.id === prev)) return prev;
        return list[0]?.id ?? null;
      });
    } catch (err) {
      if (reqId !== threadsReqSeqRef.current) return;
      setError(
        err instanceof Error
          ? err.message
          : 'Gagal memuat daftar percakapan pelanggan.'
      );
    } finally {
      if (reqId === threadsReqSeqRef.current) {
        setLoadingThreads(false);
      }
    }
  }, [activeSellerId, allowed, scopeContext]);

  useEffect(() => {
    if (lastScopeKeyRef.current !== scopeKey) {
      lastScopeKeyRef.current = scopeKey;
      threadsReqSeqRef.current += 1;
      messagesReqSeqRef.current += 1;
      setThreads([]);
      setSelectedThreadId(null);
      setMessages([]);
      setError(null);
    }
    void loadThreads();
  }, [loadThreads, scopeKey]);

  const selectedThread = useMemo(
    () => threads.find((t) => t.id === selectedThreadId) ?? null,
    [selectedThreadId, threads]
  );

  const isSelectedThreadInScope = Boolean(
    selectedThread &&
      (!activeSellerId || selectedThread.seller_id === activeSellerId) &&
      (isExecutive ||
        !selectedThread.kota ||
        selectedThread.kota.toLowerCase() === scopeContext.branchId.toLowerCase())
  );

  const loadMessages = useCallback(
    async (threadId: string, silent = false) => {
      if (!allowed) return;
      const reqId = ++messagesReqSeqRef.current;
      if (!silent) setLoadingMessages(true);
      try {
        const msgs = await fetchStoreChatMessages(scopeContext, threadId);
        if (reqId !== messagesReqSeqRef.current) return;

        setError(null);
        setMessages(msgs);
        setThreads((prev) =>
          prev.some((t) => t.id === threadId && t.unread_for_seller > 0)
            ? prev.map((t) =>
                t.id === threadId ? { ...t, unread_for_seller: 0 } : t
              )
            : prev
        );
      } catch (err) {
        if (reqId !== messagesReqSeqRef.current) return;
        if (!silent) {
          setError(
            err instanceof Error
              ? err.message
              : 'Gagal memuat percakapan pelanggan.'
          );
        }
      } finally {
        if (!silent && reqId === messagesReqSeqRef.current) {
          setLoadingMessages(false);
        }
      }
    },
    [allowed, scopeContext]
  );

  const activeThreadId = isSelectedThreadInScope ? selectedThread?.id : undefined;

  useEffect(() => {
    if (selectedThread?.seller_id) {
      setPickerSellerId(selectedThread.seller_id);
    }
    setStagedAttachments([]);
    setPlusMenuOpen(false);
    setPlusView('menu');
    setMediaNotice(null);
  }, [activeThreadId, selectedThread?.seller_id]);

  useEffect(() => {
    if (!plusMenuOpen) return;
    const handleOutside = (event: MouseEvent) => {
      if (
        plusContainerRef.current &&
        !plusContainerRef.current.contains(event.target as Node)
      ) {
        setPlusMenuOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPlusMenuOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [plusMenuOpen]);

  useEffect(() => {
    if (!plusMenuOpen || plusView !== 'product') return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        setLoadingPicker(true);
        setPickerError(null);
        try {
          const res = await fetchProducts({
            seller_id: pickerSellerId,
            q: pickerQuery.trim() || undefined,
            limit: 30,
          });
          if (!cancelled) {
            setPickerProducts(res.items || []);
          }
        } catch (err) {
          if (!cancelled) {
            setPickerError(
              err instanceof Error ? err.message : 'Gagal memuat produk cabang.'
            );
          }
        } finally {
          if (!cancelled) {
            setLoadingPicker(false);
          }
        }
      })();
    }, 150);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [pickerQuery, pickerSellerId, plusMenuOpen, plusView]);

  useEffect(() => {
    if (!allowed || !activeThreadId) {
      messagesReqSeqRef.current += 1;
      setMessages([]);
      return;
    }
    void loadMessages(activeThreadId);
    const interval = window.setInterval(() => {
      void loadMessages(activeThreadId, true);
    }, 5000);
    return () => window.clearInterval(interval);
  }, [activeThreadId, allowed, loadMessages]);

  const filteredThreads = useMemo(() => {
    const q = threadQuery.trim().toLowerCase();
    if (!q) return threads;
    return threads.filter(
      (t) =>
        t.buyer_name.toLowerCase().includes(q) ||
        (t.buyer_phone || '').toLowerCase().includes(q) ||
        t.seller_name.toLowerCase().includes(q) ||
        (t.product_name || '').toLowerCase().includes(q) ||
        t.last_message.toLowerCase().includes(q)
    );
  }, [threadQuery, threads]);

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedThread || sending) return;
    const cleanText = draft.trim();
    if (!cleanText && stagedAttachments.length === 0) return;

    const cleanSender =
      selectedThread.seller_name ||
      findSellerByBranch(scopeContext.branchId)?.name ||
      'Kopibara';
    const attachmentsToSend = [...stagedAttachments];
    const fallbackPreview =
      attachmentsToSend[0]?.type === 'product'
        ? `[Produk] ${attachmentsToSend[0].name || 'Produk Etalase'}`.slice(0, 140)
        : '[Lampiran]';

    setSending(true);
    setError(null);
    setMediaNotice(null);
    try {
      const created = await sendStoreChatMessage(
        scopeContext,
        selectedThread.id,
        cleanSender,
        cleanText,
        attachmentsToSend
      );
      setMessages((prev) => [...prev, created]);
      setDraft('');
      setStagedAttachments([]);
      setPlusMenuOpen(false);
      setThreads((prev) =>
        prev.map((t) =>
          t.id === selectedThread.id
            ? {
                ...t,
                last_message: cleanText ? cleanText.slice(0, 140) : fallbackPreview,
                unread_for_seller: 0,
                updated_at: created.created_at,
              }
            : t
        )
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Gagal mengirim balasan pesan.'
      );
    } finally {
      setSending(false);
    }
  };

  const handleStageProduct = (product: ShopProduct) => {
    setMediaNotice(null);
    setStagedAttachments((prev) => {
      if (prev.length >= 5) return prev;
      if (prev.some((att) => att.type === 'product' && att.product_id === product.id)) {
        return prev;
      }
      return [
        ...prev,
        {
          type: 'product',
          product_id: product.id,
          seller_id: product.seller_id,
          seller_name: product.seller_name,
          name: product.name,
          category: product.category,
          price: product.price,
          stock: product.stock,
          image_url: product.image_url,
        },
      ];
    });
    setPlusMenuOpen(false);
    setPlusView('menu');
  };

  if (!allowed) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-[22px] font-semibold tracking-tight text-beesa-ink sm:text-[26px]">
            Kotak Masuk Pelanggan
          </h1>
          <p className="mt-1 text-xs text-beesa-muted">
            Kotak masuk percakapan pelanggan per cabang Kopibara.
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
              Peran Analis Regional difokuskan untuk memantau <strong className="text-beesa-ink">Ringkasan Bisnis</strong> dan{' '}
              <strong className="text-beesa-ink">Tanya Data &amp; Suara</strong>. Hubungi{' '}
              <strong className="text-beesa-ink">Eksekutif</strong> apabila Anda memerlukan hak akses untuk membalas pesan pelanggan cabang.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const totalUnread = threads.reduce(
    (sum, t) => sum + (t.unread_for_seller || 0),
    0
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[26px]">
            Kotak Masuk Pelanggan
          </h1>
          {totalUnread > 0 && (
            <span className="rounded-[2px] bg-beesa-amber px-2 py-0.5 text-[11px] font-bold text-white tabular-nums">
              {totalUnread} belum dibaca
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isExecutive && (
            <select
              aria-label="Filter Cabang Pesan"
              value={execSellerFilter}
              onChange={(e) => {
                threadsReqSeqRef.current += 1;
                messagesReqSeqRef.current += 1;
                setThreads([]);
                setSelectedThreadId(null);
                setMessages([]);
                setError(null);
                setExecSellerFilter(e.target.value);
              }}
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
            onClick={() => {
              void loadThreads();
              if (isSelectedThreadInScope && selectedThread) {
                void loadMessages(selectedThread.id);
              }
            }}
            disabled={loadingThreads || loadingMessages}
            title="Muat Ulang"
            aria-label="Muat Ulang"
            className="inline-flex h-8 w-8 items-center justify-center rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-50"
          >
            <RefreshCw
              className={`h-[18px] w-[18px] ${
                loadingThreads || loadingMessages ? 'animate-spin' : ''
              }`}
              strokeWidth={1.8}
            />
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-[2px] border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.6} />
          <span>{error}</span>
        </div>
      )}

      {/* Architectural 2-Pane Split Inbox (full height, narrower thread rail) */}
      <div className="flex h-[calc(100vh-156px)] min-h-[540px] flex-col overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface lg:flex-row">
        {/* Left Pane: Thread List */}
        <div className="flex max-h-[260px] flex-col border-b border-beesa-border bg-beesa-surface-alt lg:max-h-none lg:w-[270px] lg:shrink-0 lg:border-b-0 lg:border-r">
          <div className="border-b border-beesa-border bg-beesa-surface p-3">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-beesa-muted"
                strokeWidth={1.6}
              />
              <input
                type="text"
                value={threadQuery}
                onChange={(e) => setThreadQuery(e.target.value)}
                placeholder="Cari nama pelanggan, sajian, cabang..."
                aria-label="Cari percakapan pelanggan"
                className="w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt py-1.5 pl-8 pr-3 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
              />
            </div>
          </div>

          <div className="flex-1 divide-y divide-beesa-border overflow-y-auto">
            {loadingThreads && threads.length === 0 ? (
              <div className="p-6 text-center text-xs text-beesa-muted">
                Memuat daftar percakapan...
              </div>
            ) : filteredThreads.length === 0 ? (
              <div className="p-6 text-center text-xs text-beesa-muted">
                {threads.length === 0
                  ? 'Belum ada pesan masuk dari cabang mana pun.'
                  : 'Tidak ada percakapan yang cocok dengan pencarian.'}
              </div>
            ) : (
              filteredThreads.map((thread) => {
                const isSelected = thread.id === selectedThreadId;
                return (
                  <button
                    key={thread.id}
                    type="button"
                    onClick={() => setSelectedThreadId(thread.id)}
                    className={`w-full border-l-[3px] px-4 py-3.5 text-left transition ${
                      isSelected
                        ? 'border-l-beesa-amber bg-beesa-surface'
                        : 'border-l-transparent bg-transparent hover:bg-beesa-surface/70'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <User className="h-3.5 w-3.5 shrink-0 text-beesa-muted" strokeWidth={1.6} />
                          <span className="truncate text-xs font-bold text-beesa-ink">
                            {thread.buyer_name}
                          </span>
                        </div>
                        {thread.buyer_phone && (
                          <div className="mt-0.5 text-[11px] text-beesa-muted tabular-nums">
                            {thread.buyer_phone}
                          </div>
                        )}
                      </div>

                      {thread.unread_for_seller > 0 && (
                        <span className="shrink-0 rounded-[2px] bg-beesa-amber px-1.5 py-0.5 text-[10px] font-bold text-white tabular-nums">
                          {thread.unread_for_seller}
                        </span>
                      )}
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                      <span className="inline-flex items-center gap-1 rounded-[2px] bg-beesa-surface-alt px-1.5 py-0.5 text-[10px] font-semibold text-beesa-ink">
                        <Store className="h-2.5 w-2.5" strokeWidth={1.6} />
                        {thread.seller_name}
                      </span>
                      {thread.product_name && (
                        <span className="truncate rounded-[2px] bg-beesa-amber-soft px-1.5 py-0.5 text-[10px] font-medium text-beesa-amber-hover">
                          {thread.product_name}
                        </span>
                      )}
                    </div>

                    <p className="mt-1.5 truncate text-xs text-beesa-muted">
                      {thread.last_message || 'Belum ada pesan'}
                    </p>
                    <p className="mt-1 text-[10px] text-beesa-muted/80">
                      {formatDateTime(thread.updated_at)}
                    </p>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Right Pane: Active Message Stream */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {selectedThread ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-beesa-border bg-beesa-surface px-5 py-3.5">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-bold text-beesa-ink">
                      {selectedThread.buyer_name}
                    </h3>
                    <span className="rounded-[2px] bg-beesa-surface-alt px-2 py-0.5 text-[11px] font-semibold text-beesa-ink">
                      {selectedThread.seller_name}
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs text-beesa-muted">
                    {selectedThread.buyer_phone ? `WhatsApp: ${selectedThread.buyer_phone}` : 'Pelanggan Etalase'}
                    {selectedThread.product_name
                      ? ` · Topik: ${selectedThread.product_name}`
                      : ''}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => void loadMessages(selectedThread.id)}
                  disabled={loadingMessages}
                  title="Muat Ulang Pesan"
                  aria-label="Muat Ulang Pesan"
                  className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-[18px] w-[18px] ${loadingMessages ? 'animate-spin' : ''}`}
                    strokeWidth={1.8}
                  />
                </button>
              </div>

              <div className="flex-1 space-y-3 overflow-y-auto bg-beesa-surface-alt p-5">
                {loadingMessages && messages.length === 0 ? (
                  <p className="py-12 text-center text-xs text-beesa-muted">
                    Memuat riwayat pesan...
                  </p>
                ) : messages.length === 0 ? (
                  <p className="py-12 text-center text-xs text-beesa-muted">
                    Belum ada pesan dalam percakapan ini.
                  </p>
                ) : (
                  messages.map((msg) => {
                    const isSeller = msg.sender_role === 'seller';
                    return (
                      <div
                        key={msg.id}
                        className={`flex ${isSeller ? 'justify-end' : 'justify-start'}`}
                      >
                        <div
                          className={`max-w-[78%] rounded-[2px] border px-4 py-2.5 text-xs ${
                            isSeller
                              ? 'border-beesa-slate-deep bg-beesa-slate-deep text-white'
                              : 'border-beesa-border bg-beesa-surface text-beesa-ink'
                          }`}
                        >
                          <div
                            className={`mb-1 flex items-center gap-2 text-[10px] ${
                              isSeller ? 'text-beesa-amber-bright' : 'text-beesa-muted'
                            }`}
                          >
                            <span className="font-bold">{msg.sender_name}</span>
                            <span>
                              ({isSeller ? 'Cabang Kopibara' : 'Pelanggan'})
                            </span>
                          </div>
                          {msg.text && (
                            <div className="whitespace-pre-wrap text-xs leading-relaxed">
                              {msg.text}
                            </div>
                          )}
                          {Array.isArray(msg.attachments) && msg.attachments.length > 0 && (
                            <div className={`${msg.text ? 'mt-2' : ''} space-y-1.5`}>
                              {msg.attachments.map((att, idx) =>
                                att.type === 'product' ? (
                                  <div
                                    key={`${msg.id}-att-${idx}`}
                                    className="flex items-center gap-2.5 rounded-[2px] border border-beesa-border bg-beesa-surface p-2 text-beesa-ink"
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
                                      className="h-11 w-11 shrink-0 rounded-[2px] border border-beesa-border object-cover"
                                    />
                                    <div className="min-w-0 flex-1">
                                      {att.seller_name && (
                                        <span className="inline-block rounded-[2px] bg-beesa-amber-soft px-1.5 py-0.5 text-[9.5px] font-bold uppercase text-beesa-amber-hover">
                                          {att.seller_name}
                                        </span>
                                      )}
                                      <p className="mt-0.5 truncate text-xs font-bold text-beesa-ink">
                                        {att.name || 'Produk Etalase'}
                                      </p>
                                      <div className="mt-0.5 flex items-center gap-2 text-[11px]">
                                        {typeof att.price === 'number' && (
                                          <span className="font-semibold text-beesa-amber-hover tabular-nums">
                                            {formatIDR(att.price)}
                                          </span>
                                        )}
                                        {typeof att.stock === 'number' && (
                                          <span className="text-beesa-muted tabular-nums">
                                            Stok: {att.stock}
                                          </span>
                                        )}
                                      </div>
                                    </div>
                                  </div>
                                ) : (
                                  <div
                                    key={`${msg.id}-att-${idx}`}
                                    className="flex items-center gap-1.5 rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-2 py-1 text-[11px] text-beesa-ink"
                                  >
                                    <FileText className="h-3.5 w-3.5 text-beesa-amber" strokeWidth={1.7} />
                                    <span className="truncate font-medium">
                                      {att.name || 'Lampiran'}
                                    </span>
                                  </div>
                                )
                              )}
                            </div>
                          )}
                          <div
                            className={`mt-1 text-right text-[10px] ${
                              isSeller ? 'text-slate-300' : 'text-beesa-muted'
                            }`}
                          >
                            {formatDateTime(msg.created_at)}
                          </div>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              <form
                onSubmit={handleSend}
                className="border-t border-beesa-border bg-beesa-surface p-3.5 space-y-2"
              >
                {mediaNotice && (
                  <div className="flex items-center justify-between gap-2 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft px-3 py-1.5 text-[11px] text-beesa-amber-hover">
                    <span>{mediaNotice}</span>
                    <button
                      type="button"
                      onClick={() => setMediaNotice(null)}
                      aria-label="Tutup pemberitahuan"
                      className="shrink-0 hover:text-beesa-ink"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}

                {stagedAttachments.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {stagedAttachments.map((att, idx) => (
                      <span
                        key={`${att.type}-${att.product_id || idx}`}
                        className="inline-flex items-center gap-1.5 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft/60 px-2 py-1 text-[11px] text-beesa-ink"
                      >
                        <Package className="h-3.5 w-3.5 shrink-0 text-beesa-amber" strokeWidth={1.7} />
                        <span className="font-semibold text-beesa-amber-hover">
                          {att.seller_name || 'Produk'}:
                        </span>
                        <span className="max-w-[180px] truncate font-medium">
                          {att.name}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            setStagedAttachments((prev) => prev.filter((_, i) => i !== idx))
                          }
                          aria-label={`Hapus ${att.name || 'lampiran'}`}
                          className="ml-0.5 text-beesa-muted hover:text-rose-700"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                )}

                <div className="flex flex-col gap-2 sm:flex-row">
                  <div
                    ref={plusContainerRef}
                    className="relative flex flex-1 items-center rounded-[2px] border border-beesa-border bg-beesa-surface-alt focus-within:border-beesa-amber focus-within:bg-white"
                  >
                    <input
                      type="text"
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      placeholder={`Balas pesan untuk ${selectedThread.buyer_name}...`}
                      aria-label="Isi Balasan Pesan"
                      className="flex-1 min-w-0 bg-transparent py-2 pl-3.5 pr-1 text-xs text-beesa-ink focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        setMediaNotice(null);
                        setPlusView('menu');
                        setPlusMenuOpen((prev) => !prev);
                      }}
                      aria-expanded={plusMenuOpen}
                      aria-label="Tambah gambar, dokumen, atau produk etalase"
                      title="Tambah gambar, dokumen, atau produk etalase"
                      className={`mr-1 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[2px] transition ${
                        plusMenuOpen
                          ? 'bg-beesa-amber-soft text-beesa-amber-hover'
                          : 'text-beesa-muted hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover'
                      }`}
                    >
                      <Plus className="h-4 w-4" strokeWidth={2} />
                    </button>

                    {plusMenuOpen && (
                      <div className="absolute bottom-full right-0 z-30 mb-2 w-72 max-w-[calc(100vw-3rem)] overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface shadow-xl">
                        {plusView === 'menu' ? (
                          <div className="space-y-0.5 p-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setPlusMenuOpen(false);
                                setMediaNotice(
                                  'Unggah gambar akan dihubungkan setelah penyimpanan AWS S3 Bucket aktif. Lampiran Produk Etalase sudah siap dikirim.'
                                );
                              }}
                              className="flex w-full items-center gap-2.5 rounded-[2px] px-2.5 py-2 text-left transition hover:bg-beesa-amber-soft/50"
                            >
                              <ImageIcon className="h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.8} />
                              <div className="min-w-0 flex-1">
                                <p className="text-xs font-semibold text-beesa-ink leading-none">
                                  Gambar
                                </p>
                                <p className="mt-0.5 text-[10.5px] text-beesa-muted">
                                  PNG, JPG, WEBP
                                </p>
                              </div>
                              <span className="rounded-[2px] bg-beesa-surface-alt px-1.5 py-0.5 text-[9.5px] font-semibold text-beesa-muted">
                                Menunggu S3
                              </span>
                            </button>

                            <button
                              type="button"
                              onClick={() => {
                                setPlusMenuOpen(false);
                                setMediaNotice(
                                  'Unggah dokumen akan dihubungkan setelah penyimpanan AWS S3 Bucket aktif. Lampiran Produk Etalase sudah siap dikirim.'
                                );
                              }}
                              className="flex w-full items-center gap-2.5 rounded-[2px] px-2.5 py-2 text-left transition hover:bg-beesa-amber-soft/50"
                            >
                              <FileText className="h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.8} />
                              <div className="min-w-0 flex-1">
                                <p className="text-xs font-semibold text-beesa-ink leading-none">
                                  Dokumen
                                </p>
                                <p className="mt-0.5 text-[10.5px] text-beesa-muted">
                                  PDF, CSV, XLSX
                                </p>
                              </div>
                              <span className="rounded-[2px] bg-beesa-surface-alt px-1.5 py-0.5 text-[9.5px] font-semibold text-beesa-muted">
                                Menunggu S3
                              </span>
                            </button>

                            <button
                              type="button"
                              onClick={() => {
                                setPickerQuery('');
                                setPlusView('product');
                              }}
                              className="flex w-full items-center gap-2.5 rounded-[2px] px-2.5 py-2 text-left transition hover:bg-beesa-amber-soft/50"
                            >
                              <Package className="h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.8} />
                              <div className="min-w-0 flex-1">
                                <p className="text-xs font-semibold text-beesa-ink leading-none">
                                  Produk Etalase
                                </p>
                                <p className="mt-0.5 text-[10.5px] text-beesa-muted">
                                  Pilih cabang &amp; kirim kartu sajian
                                </p>
                              </div>
                              <ChevronRight className="h-3.5 w-3.5 text-beesa-muted" />
                            </button>
                          </div>
                        ) : (
                          <div>
                            <div className="flex items-center gap-1.5 border-b border-beesa-border bg-beesa-surface-alt px-2.5 py-2">
                              <button
                                type="button"
                                onClick={() => setPlusView('menu')}
                                aria-label="Kembali ke menu lampiran"
                                className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[2px] text-beesa-muted hover:bg-white hover:text-beesa-ink"
                              >
                                <ChevronLeft className="h-3.5 w-3.5" />
                              </button>
                              <select
                                aria-label="Pilih cabang produk etalase"
                                value={pickerSellerId}
                                onChange={(e) => setPickerSellerId(e.target.value)}
                                className="h-7 min-w-0 flex-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-2 text-xs font-semibold text-beesa-ink focus:border-beesa-amber focus:outline-none"
                              >
                                {KOPI_BARA_BRANCHES.map((b) => (
                                  <option key={b.sellerId} value={b.sellerId}>
                                    {b.name} ({b.kota})
                                  </option>
                                ))}
                              </select>
                            </div>

                            <div className="border-b border-beesa-border p-2">
                              <input
                                type="text"
                                value={pickerQuery}
                                onChange={(e) => setPickerQuery(e.target.value)}
                                placeholder="Cari produk cabang..."
                                aria-label="Cari produk etalase"
                                className="w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-2.5 py-1.5 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
                              />
                            </div>

                            <div className="max-h-52 divide-y divide-beesa-border overflow-y-auto">
                              {loadingPicker ? (
                                <p className="p-4 text-center text-xs text-beesa-muted">
                                  Memuat produk...
                                </p>
                              ) : pickerError ? (
                                <p className="p-4 text-center text-xs text-rose-700">
                                  {pickerError}
                                </p>
                              ) : pickerProducts.length === 0 ? (
                                <p className="p-4 text-center text-xs text-beesa-muted">
                                  Tidak ada produk ditemukan.
                                </p>
                              ) : (
                                pickerProducts.map((prod) => (
                                  <button
                                    key={prod.id}
                                    type="button"
                                    onClick={() => handleStageProduct(prod)}
                                    className="flex w-full items-center gap-2.5 px-2.5 py-2 text-left transition hover:bg-beesa-amber-soft/45"
                                  >
                                    <img
                                      src={
                                        prod.image_url ||
                                        productFallbackSvg(prod.name, prod.category)
                                      }
                                      alt={prod.name}
                                      onError={(e) => {
                                        e.currentTarget.src = productFallbackSvg(
                                          prod.name,
                                          prod.category
                                        );
                                      }}
                                      className="h-9 w-9 shrink-0 rounded-[2px] border border-beesa-border object-cover"
                                    />
                                    <div className="min-w-0 flex-1">
                                      <p className="truncate text-xs font-semibold text-beesa-ink">
                                        {prod.name}
                                      </p>
                                      <p className="text-[10.5px] text-beesa-muted tabular-nums">
                                        {prod.category} · Stok {prod.stock}
                                      </p>
                                    </div>
                                    <span className="shrink-0 text-xs font-bold text-beesa-amber-hover tabular-nums">
                                      {formatIDR(prod.price)}
                                    </span>
                                  </button>
                                ))
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  <button
                    type="submit"
                    disabled={sending || (!draft.trim() && stagedAttachments.length === 0)}
                    className="inline-flex items-center justify-center gap-1.5 rounded-[2px] bg-beesa-amber px-4 py-2 text-xs font-semibold text-white transition hover:bg-beesa-amber-hover disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" strokeWidth={1.6} />
                    <span>{sending ? 'Mengirim...' : 'Kirim Balasan'}</span>
                  </button>
                </div>
              </form>
            </>
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
              <MessageCircle className="h-10 w-10 text-beesa-border" strokeWidth={1.4} />
              <p className="mt-2.5 text-sm font-semibold text-beesa-ink">
                {threads.length === 0
                  ? 'Kotak Masuk Masih Kosong'
                  : 'Pilih percakapan pelanggan di panel kiri'}
              </p>
              <p className="mt-1 max-w-sm text-xs text-beesa-muted">
                {threads.length === 0
                  ? 'Percakapan akan muncul otomatis saat pelanggan dari tiap cabang mengirim pesan.'
                  : 'Pesan dari pembeli di etalase Kopibara akan tampil otomatis di sini.'}
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
