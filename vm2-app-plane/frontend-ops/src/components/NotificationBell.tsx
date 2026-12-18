import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Bell, CheckCheck, RefreshCw } from 'lucide-react';
import {
  AppNotificationItem,
  fetchNotifications,
  formatDateTime,
  markAllNotificationsRead,
  markNotificationRead,
  NotificationCategory,
  ScopeContext,
} from '../services/api';

interface NotificationBellProps {
  scopeContext: ScopeContext;
  onNavigate: (targetPage: string) => void;
}

type FilterKey = 'all' | 'stock' | 'approval' | 'chat' | 'error';

const CATEGORY_META: Record<
  NotificationCategory,
  { label: string; pillClass: string; dotClass: string }
> = {
  error: {
    label: 'Error',
    pillClass: 'border-rose-200 bg-rose-50 text-rose-700',
    dotClass: 'bg-rose-600',
  },
  stock: {
    label: 'Stok',
    pillClass: 'border-amber-200 bg-beesa-amber-soft text-beesa-amber-hover',
    dotClass: 'bg-beesa-amber',
  },
  approval: {
    label: 'Persetujuan',
    pillClass: 'border-teal-200 bg-beesa-teal-soft text-beesa-teal',
    dotClass: 'bg-beesa-teal',
  },
  chat: {
    label: 'Chat',
    pillClass: 'border-beesa-border bg-beesa-surface-alt text-beesa-ink',
    dotClass: 'bg-beesa-slate-deep',
  },
  order: {
    label: 'Pesanan',
    pillClass: 'border-beesa-border bg-beesa-surface-alt text-beesa-muted',
    dotClass: 'bg-beesa-slate',
  },
};

export const NotificationBell: React.FC<NotificationBellProps> = ({
  scopeContext,
  onNavigate,
}) => {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<FilterKey>('all');
  const [items, setItems] = useState<AppNotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [markingAll, setMarkingAll] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const visibleTabs = useMemo(() => {
    const allTabs: Array<{ key: FilterKey; label: string }> = [
      { key: 'all', label: 'Semua' },
    ];
    if (scopeContext.scope !== 'regional') {
      allTabs.push(
        { key: 'stock', label: 'Stok' },
        { key: 'approval', label: 'Persetujuan' },
        { key: 'chat', label: 'Chat' }
      );
    }
    if (scopeContext.scope !== 'operator') {
      allTabs.push({ key: 'error', label: 'Error' });
    }
    return allTabs;
  }, [scopeContext.scope]);

  useEffect(() => {
    if (!visibleTabs.some((t) => t.key === filter)) {
      setFilter('all');
    }
  }, [filter, visibleTabs]);

  const loadNotifications = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const res = await fetchNotifications(scopeContext, { limit: 35 });
        setItems(res.items);
        setUnreadCount(res.unread_count);
        setError(null);
      } catch (err) {
        if (!silent) {
          setError(
            err instanceof Error ? err.message : 'Gagal memuat notifikasi.'
          );
        }
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [scopeContext]
  );

  useEffect(() => {
    void loadNotifications(false);
    const intervalId = window.setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return;
      void loadNotifications(true);
    }, 30_000);

    const handleVisibility = () => {
      if (!document.hidden) {
        void loadNotifications(true);
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [loadNotifications]);

  useEffect(() => {
    if (!open) return;
    void loadNotifications(true);
    const handleOutside = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [loadNotifications, open]);

  const filteredItems = useMemo(() => {
    if (filter === 'all') return items;
    return items.filter((item) => item.category === filter);
  }, [filter, items]);

  const handleMarkAllRead = async () => {
    if (markingAll || unreadCount === 0) return;
    setMarkingAll(true);
    try {
      await markAllNotificationsRead(scopeContext);
      setItems((prev) => prev.map((item) => ({ ...item, is_read: true })));
      setUnreadCount(0);
    } catch {
      // Keep UI state intact on transient error
    } finally {
      setMarkingAll(false);
    }
  };

  const handleClickItem = async (item: AppNotificationItem) => {
    if (!item.is_read) {
      setItems((prev) =>
        prev.map((row) => (row.id === item.id ? { ...row, is_read: true } : row))
      );
      setUnreadCount((prev) => Math.max(0, prev - 1));
      try {
        await markNotificationRead(scopeContext, item.id);
      } catch {
        // Best-effort read receipt
      }
    }
    setOpen(false);
    const rawTarget = item.target_page || 'dashboard';
    const mappedTarget =
      rawTarget === 'store'
        ? item.category === 'stock' || item.event_type.includes('stock')
          ? 'inventory'
          : 'orders'
        : rawTarget;
    onNavigate(mappedTarget);
  };

  return (
    <div className="relative" ref={containerRef}>
      {/* Borderless Bell Trigger Button */}
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label="Notifikasi"
        title="Pusat Notifikasi"
        onClick={() => setOpen((prev) => !prev)}
        className="relative inline-flex h-9 w-9 items-center justify-center rounded-full text-slate-200 transition hover:bg-beesa-slate/70 hover:text-beesa-amber-bright"
      >
        <Bell className="h-[18px] w-[18px]" strokeWidth={1.8} />
        {unreadCount > 0 && (
          <span className="absolute right-1 top-1 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-beesa-amber px-1 text-[10px] font-bold leading-none text-white ring-2 ring-beesa-slate-deep tabular-nums">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Pusat Notifikasi Beesa"
          className="absolute right-0 z-50 mt-2 w-[360px] max-w-[92vw] overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface text-beesa-ink shadow-xl"
        >
          <div className="flex items-center justify-between border-b border-beesa-border bg-beesa-canvas px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold text-beesa-ink">Notifikasi</span>
              <span className="rounded-[2px] bg-beesa-amber-soft px-1.5 py-0.5 text-[10.5px] font-semibold text-beesa-amber-hover tabular-nums">
                {unreadCount} belum dibaca
              </span>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={markingAll || unreadCount === 0}
                onClick={() => void handleMarkAllRead()}
                className="inline-flex items-center gap-1 text-[11px] font-semibold text-beesa-amber hover:text-beesa-amber-hover disabled:opacity-40"
              >
                <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.8} />
                <span>Tandai dibaca</span>
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void loadNotifications(false)}
                title="Muat ulang notifikasi"
                aria-label="Muat ulang notifikasi"
                className="inline-flex h-7 w-7 items-center justify-center rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-40"
              >
                <RefreshCw
                  className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`}
                  strokeWidth={1.8}
                />
              </button>
            </div>
          </div>

          <div className="flex items-center gap-1 overflow-x-auto border-b border-beesa-border bg-beesa-surface px-3 py-2">
            {visibleTabs.map((tab) => {
              const active = filter === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setFilter(tab.key)}
                  className={`shrink-0 rounded-[2px] px-2 py-1 text-[11px] font-semibold transition ${
                    active
                      ? 'bg-beesa-slate-deep text-white'
                      : 'text-beesa-muted hover:bg-beesa-surface-alt hover:text-beesa-ink'
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {error && (
            <div className="border-b border-rose-200 bg-rose-50 px-4 py-2 text-[11px] text-rose-700">
              {error}
            </div>
          )}

          <div className="max-h-[360px] divide-y divide-beesa-border overflow-y-auto bg-beesa-surface">
            {loading && items.length === 0 ? (
              <div className="px-4 py-8 text-center text-xs text-beesa-muted">
                Memuat notifikasi...
              </div>
            ) : filteredItems.length === 0 ? (
              <div className="px-4 py-8 text-center text-xs text-beesa-muted">
                Belum ada notifikasi pada kategori ini.
              </div>
            ) : (
              filteredItems.map((item) => {
                const meta = CATEGORY_META[item.category] ?? CATEGORY_META.error;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void handleClickItem(item)}
                    className={`flex w-full items-start gap-3 px-4 py-3 text-left transition hover:bg-beesa-canvas ${
                      item.is_read ? 'opacity-75' : 'bg-[#FFFDF7]'
                    }`}
                  >
                    <span
                      className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                        item.is_read ? 'bg-slate-300' : meta.dotClass
                      }`}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`inline-block rounded-[2px] border px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.04em] ${meta.pillClass}`}
                        >
                          {meta.label}
                        </span>
                        <span className="shrink-0 text-[10.5px] text-beesa-muted">
                          {formatDateTime(item.created_at)}
                        </span>
                      </div>
                      <p
                        className={`mt-1.5 text-xs leading-snug text-beesa-ink ${
                          item.is_read ? 'font-medium' : 'font-semibold'
                        }`}
                      >
                        {item.title}
                      </p>
                      <p className="mt-0.5 text-[11px] leading-snug text-beesa-muted">
                        {item.message}
                      </p>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};
