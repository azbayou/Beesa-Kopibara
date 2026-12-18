import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  BarChart3,
  CheckSquare,
  ChevronDown,
  ChevronLeft,
  ClipboardEdit,
  Lock,
  LogOut,
  Menu,
  MessageCircle,
  Package,
  ShoppingBag,
  Sparkles,
  Users,
  X,
} from 'lucide-react';
import { NotificationBell } from './components/NotificationBell';
import { AnalyticsChatPage } from './pages/AnalyticsChatPage';
import { ApprovalPage } from './pages/ApprovalPage';
import { CustomerChatPage } from './pages/CustomerChatPage';
import { IngestPage } from './pages/IngestPage';
import { KopibaraStorefrontApp } from './pages/KopibaraStorefrontApp';
import { LoginPage } from './pages/LoginPage';
import { OpsDashboardPage } from './pages/OpsDashboardPage';
import { OrdersManagementPage } from './pages/OrdersManagementPage';
import { ProductsInventoryPage } from './pages/ProductsInventoryPage';
import { UserManagementPage } from './pages/UserManagementPage';
import {
  AuthUser,
  canIngest,
  canManageStore,
  canManageUsers,
  canViewApprovals,
  fetchCurrentUser,
  logoutSession,
  ScopeContext,
  setUnauthorizedHandler,
  UserScopeRole,
} from './services/api';

type PageKey =
  | 'dashboard'
  | 'analytics'
  | 'orders'
  | 'inventory'
  | 'chat'
  | 'ingest'
  | 'approval'
  | 'users';

interface NavItemConfig {
  key: PageKey;
  label: string;
  icon: React.ReactNode;
  isAllowed: (role: UserScopeRole) => boolean;
  executiveOnly?: boolean;
  inTopbar?: boolean;
  isDrawerToggle?: boolean;
}

const ROLE_LABELS: Record<UserScopeRole, string> = {
  executive: 'Eksekutif',
  supervisor: 'Supervisor',
  operator: 'Operator',
  regional: 'Analis Regional',
};

const ROLE_DESCRIPTIONS: Record<UserScopeRole, string> = {
  executive: 'Akses penuh seluruh cabang untuk analitik, stok, pesanan, persetujuan data, dan kelola pengguna.',
  supervisor: 'Mengelola cabang terkait, menyetujui catatan penjualan, serta melihat ringkasan bisnis.',
  operator: 'Mengelola pesanan, stok, pesan pelanggan, dan mencatat penjualan cabang terkait.',
  regional: 'Pemantauan ringkasan bisnis dan asisten tanya data sesuai cabang terkait.',
};

const ALL_PAGES: NavItemConfig[] = [
  {
    key: 'dashboard',
    label: 'Dashboard',
    icon: <BarChart3 className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: () => true,
  },
  {
    key: 'analytics',
    label: 'Bee Assistant',
    icon: <Sparkles className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: () => true,
    isDrawerToggle: true,
  },
  {
    key: 'orders',
    label: 'Pesanan & Pengiriman',
    icon: <ShoppingBag className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: canManageStore,
  },
  {
    key: 'inventory',
    label: 'Produk & Stok',
    icon: <Package className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: canManageStore,
  },
  {
    key: 'chat',
    label: 'Pesan Pelanggan',
    icon: <MessageCircle className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: canManageStore,
  },
  {
    key: 'ingest',
    label: 'Input Penjualan',
    icon: <ClipboardEdit className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: canIngest,
  },
  {
    key: 'approval',
    label: 'Persetujuan Data',
    icon: <CheckSquare className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: canViewApprovals,
  },
  {
    key: 'users',
    label: 'Kelola Pengguna',
    icon: <Users className="h-4 w-4" strokeWidth={1.6} />,
    isAllowed: canManageUsers,
    executiveOnly: true,
  },
];

function isPageAllowedForRole(page: PageKey, role: UserScopeRole): boolean {
  const found = ALL_PAGES.find((item) => item.key === page);
  return found ? found.isAllowed(role) : false;
}

export function App() {
  const isShopMode =
    typeof window !== 'undefined' &&
    (window.location.hostname.startsWith('shop.') ||
      window.location.hostname.includes('kopibara') ||
      window.location.port === '8089' ||
      window.location.pathname.startsWith('/shop'));

  if (isShopMode) {
    return <KopibaraStorefrontApp />;
  }

  return <BeesaPlatformApp />;
}

function BeesaPlatformApp() {
  const [activePage, setActivePage] = useState<PageKey>('dashboard');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [assistantMounted, setAssistantMounted] = useState(false);
  const [assistantWidth, setAssistantWidth] = useState(380);
  const [isDraggingAssistant, setIsDraggingAssistant] = useState(false);
  const [isDesktop, setIsDesktop] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(min-width: 1024px)').matches
      : true
  );
  const [mainPaneWidth, setMainPaneWidth] = useState(1024);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const profileMenuRef = useRef<HTMLDivElement | null>(null);
  const mainPaneRef = useRef<HTMLElement | null>(null);
  const dragStateRef = useRef<{ active: boolean; startX: number; startWidth: number }>({
    active: false,
    startX: 0,
    startWidth: 380,
  });

  const [authStatus, setAuthStatus] = useState<
    'loading' | 'unauthenticated' | 'authenticated'
  >('loading');
  const [authEnabled, setAuthEnabled] = useState(true);
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);

  useEffect(() => {
    if (assistantOpen) {
      setAssistantMounted(true);
    }
  }, [assistantOpen]);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return;
    }
    const mq = window.matchMedia('(min-width: 1024px)');
    setIsDesktop(mq.matches);
    const onChange = (event: MediaQueryListEvent) => setIsDesktop(event.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    const el = mainPaneRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          setMainPaneWidth(Math.round(entry.contentRect.width));
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [authStatus, assistantOpen]);

  useEffect(() => {
    if (!isDraggingAssistant) return;

    const handleMouseMove = (event: MouseEvent) => {
      if (!dragStateRef.current.active) return;
      const sidebarW = sidebarCollapsed ? 72 : 256;
      const maxW = Math.max(320, Math.min(720, window.innerWidth - sidebarW - 320));
      const delta = event.clientX - dragStateRef.current.startX;
      const nextW = Math.max(320, Math.min(maxW, dragStateRef.current.startWidth + delta));
      setAssistantWidth(nextW);
    };

    const handleMouseUp = () => {
      if (!dragStateRef.current.active) return;
      dragStateRef.current.active = false;
      setIsDraggingAssistant(false);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
    };

    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
    };
  }, [isDraggingAssistant, sidebarCollapsed]);

  const handleStartResizeAssistant = (event: React.MouseEvent) => {
    if (!assistantOpen) return;
    event.preventDefault();
    dragStateRef.current = {
      active: true,
      startX: event.clientX,
      startWidth: assistantWidth,
    };
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    setIsDraggingAssistant(true);
  };

  useEffect(() => {
    document.title = 'Beesa — Omnichannel Control Center';
    document.documentElement.style.backgroundColor = '#F8FAFC';
    document.documentElement.style.color = '#0F172A';
    let iconLink = document.querySelector<HTMLLinkElement>("link[rel='icon']");
    if (!iconLink) {
      iconLink = document.createElement('link');
      iconLink.rel = 'icon';
      document.head.appendChild(iconLink);
    }
    iconLink.type = 'image/webp';
    iconLink.href = '/beesa/logo.webp';
  }, []);

  useEffect(() => {
    let active = true;

    if (typeof window !== 'undefined') {
      const currentUrl = new URL(window.location.href);
      const urlErr = currentUrl.searchParams.get('auth_error');
      if (urlErr) {
        setAuthError(urlErr);
        currentUrl.searchParams.delete('auth_error');
        const cleaned =
          currentUrl.pathname +
          (currentUrl.searchParams.toString()
            ? `?${currentUrl.searchParams.toString()}`
            : '') +
          currentUrl.hash;
        window.history.replaceState({}, '', cleaned);
      }
    }

    setUnauthorizedHandler(() => {
      setCurrentUser(null);
      setAuthStatus('unauthenticated');
      setAuthError('session_expired');
    });

    (async () => {
      try {
        const res = await fetchCurrentUser();
        if (!active) return;
        if (res && res.authenticated && res.user) {
          setCurrentUser(res.user);
          setAuthEnabled(res.auth_enabled);
          setAuthStatus('authenticated');
          setAuthError(null);
        } else {
          setCurrentUser(null);
          setAuthStatus('unauthenticated');
        }
      } catch {
        if (!active) return;
        setCurrentUser(null);
        setAuthStatus('unauthenticated');
      }
    })();

    return () => {
      active = false;
      setUnauthorizedHandler(null);
    };
  }, []);

  const scope: UserScopeRole = currentUser?.role ?? 'executive';
  const branchId: string =
    scope === 'executive' ? 'ALL' : currentUser?.branch_id ?? 'Jakarta';

  useEffect(() => {
    if (!isPageAllowedForRole(activePage, scope)) {
      setActivePage('dashboard');
    }
  }, [activePage, scope]);

  const scopeContext = useMemo<ScopeContext>(
    () => ({
      scope,
      branchId,
      email: currentUser?.email,
      name: currentUser?.name,
    }),
    [branchId, currentUser?.email, currentUser?.name, scope]
  );

  useEffect(() => {
    if (!profileMenuOpen) return;
    const handleOutside = (event: MouseEvent) => {
      if (
        profileMenuRef.current &&
        !profileMenuRef.current.contains(event.target as Node)
      ) {
        setProfileMenuOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setProfileMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [profileMenuOpen]);

  const handleLogout = async () => {
    if (loggingOut) return;
    setProfileMenuOpen(false);
    setLoggingOut(true);
    try {
      await logoutSession();
    } catch {
      // Clear client state even if network fails
    } finally {
      setLoggingOut(false);
      setCurrentUser(null);
      setAuthError(null);
      setAuthStatus('unauthenticated');
    }
  };

  if (authStatus === 'loading') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-beesa-canvas px-4 font-sans text-beesa-ink">
        <div className="rounded-[2px] border border-beesa-border bg-beesa-surface px-8 py-6 text-center shadow-sm">
          <img
            src="/beesa/logo.webp"
            alt="Beesa"
            className="mx-auto h-10 w-10 object-contain"
          />
          <p className="mt-3 text-sm font-semibold text-beesa-ink">
            Memeriksa sesi masuk...
          </p>
          <p className="mt-1 text-xs text-beesa-muted">
            Beesa Omnichannel Control Center
          </p>
        </div>
      </div>
    );
  }

  if (authStatus !== 'authenticated' || !currentUser) {
    return <LoginPage errorCode={authError} />;
  }

  const branchLabel = branchId === 'ALL' ? 'Semua Cabang' : branchId;
  const displayName = currentUser.name || currentUser.email;
  const avatarInitial = displayName.charAt(0).toUpperCase();

  const visibleSidebarItems = ALL_PAGES.filter(
    (item) => !item.inTopbar && (!item.executiveOnly || canManageUsers(scope))
  );

  const renderNavItems = (closeDrawerOnClick: boolean, collapsed = false) => (
    <nav className="space-y-1" aria-label="Menu Control Center Beesa">
      {visibleSidebarItems.map((item) => {
        const allowed = item.isAllowed(scope);
        const isDrawerItem = Boolean(item.isDrawerToggle);
        const isDrawerActive = isDrawerItem && assistantOpen && allowed;
        const isMainActive = !isDrawerItem && activePage === item.key && allowed;
        return (
          <button
            key={item.key}
            type="button"
            disabled={!allowed}
            title={allowed ? item.label : 'Terkunci untuk peran ini'}
            onClick={() => {
              if (!allowed) return;
              if (isDrawerItem) {
                setAssistantOpen((prev) => !prev);
              } else {
                setActivePage(item.key);
              }
              if (closeDrawerOnClick) setSidebarOpen(false);
            }}
            className={`flex w-full items-center border-l-[3px] py-2.5 text-[13px] transition ${
              collapsed ? 'justify-center px-0' : 'justify-between gap-2 px-4 text-left'
            } ${
              !allowed
                ? 'cursor-not-allowed border-transparent text-slate-400/70 opacity-75'
                : isDrawerActive
                  ? 'border-beesa-amber-bright bg-beesa-amber font-semibold text-white'
                  : isMainActive
                    ? assistantOpen
                      ? 'border-beesa-amber-bright/70 bg-beesa-slate font-semibold text-white'
                      : 'border-beesa-amber-bright bg-beesa-amber font-semibold text-white'
                    : 'border-transparent text-slate-200 hover:bg-beesa-slate hover:text-white'
            }`}
          >
            <span
              className={`flex items-center ${
                collapsed ? 'justify-center' : 'gap-2.5 truncate'
              }`}
            >
              <span
                className={
                  isDrawerActive || isMainActive
                    ? 'text-white'
                    : allowed
                      ? 'text-slate-300'
                      : 'text-slate-500'
                }
              >
                {item.icon}
              </span>
              {!collapsed && <span className="truncate">{item.label}</span>}
            </span>
            {!collapsed && !allowed && (
              <Lock className="h-3.5 w-3.5 shrink-0 text-slate-400" strokeWidth={1.6} />
            )}
          </button>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-screen flex-col bg-beesa-canvas font-sans text-beesa-ink">
      {/* Unified Dark Main Header */}
      <header className="sticky top-0 z-30 flex h-16 w-full shrink-0 items-center justify-between border-b border-beesa-slate bg-beesa-slate-deep text-white">
        <div className="flex h-full shrink-0 items-center gap-3 px-4 lg:px-5">
          <button
            type="button"
            onClick={() => setSidebarOpen((prev) => !prev)}
            aria-label="Buka Menu"
            className="inline-flex rounded-[2px] border border-beesa-slate-soft bg-beesa-slate p-2 text-white hover:bg-beesa-slate-soft lg:hidden"
          >
            {sidebarOpen ? (
              <X className="h-4 w-4" strokeWidth={1.7} />
            ) : (
              <Menu className="h-4 w-4" strokeWidth={1.7} />
            )}
          </button>

          <div className="inline-flex items-center gap-2.5">
            <img
              src="/beesa/logo.webp"
              alt="Beesa"
              className="block h-9 w-9 shrink-0 object-contain"
            />
            <span className="font-brand text-[23px] font-normal leading-none tracking-[0.04em] text-white">
              Beesa<span className="text-beesa-amber-bright">.</span>
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2 pr-4 sm:pr-6 lg:pr-8">
          <NotificationBell
            scopeContext={scopeContext}
            onNavigate={(target) => {
              const candidate = (target === 'store' ? 'orders' : target) as PageKey;
              if (candidate !== 'analytics' && isPageAllowedForRole(candidate, scope)) {
                setActivePage(candidate);
              }
              setProfileMenuOpen(false);
            }}
          />

          <div className="relative" ref={profileMenuRef}>
            <button
              type="button"
              aria-expanded={profileMenuOpen}
              aria-haspopup="menu"
              title={ROLE_DESCRIPTIONS[scope]}
              onClick={() => setProfileMenuOpen((prev) => !prev)}
              className="flex items-center gap-2.5 rounded-[2px] px-2 py-1.5 text-left text-xs transition hover:bg-beesa-slate/70"
            >
              {currentUser.avatar_url ? (
                <img
                  src={currentUser.avatar_url}
                  alt={displayName}
                  referrerPolicy="no-referrer"
                  className="h-8 w-8 shrink-0 rounded-full object-cover ring-1 ring-white/20"
                />
              ) : (
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-beesa-amber text-xs font-bold text-white ring-1 ring-white/20">
                  {avatarInitial}
                </span>
              )}
              <div className="hidden min-w-0 leading-tight sm:block">
                <p className="max-w-[170px] truncate text-xs font-semibold text-white">
                  {displayName}
                </p>
                <p className="text-[10.5px] font-medium text-slate-300">
                  {ROLE_LABELS[scope]} · {branchLabel}
                </p>
              </div>
              <ChevronDown
                className={`h-3.5 w-3.5 shrink-0 text-slate-300 transition ${
                  profileMenuOpen ? 'rotate-180' : ''
                }`}
                strokeWidth={1.7}
              />
            </button>

            {profileMenuOpen && (
              <div
                role="menu"
                className="absolute right-0 z-40 mt-1.5 w-60 rounded-[2px] border border-beesa-border bg-beesa-surface text-beesa-ink shadow-md"
              >
                <div className="border-b border-beesa-border px-3 py-2.5">
                  <p className="truncate text-xs font-semibold text-beesa-ink">
                    {displayName}
                  </p>
                  <p className="mt-0.5 truncate text-[11px] text-beesa-muted">
                    {currentUser.email}
                  </p>
                  <p className="mt-1 text-[10.5px] font-semibold text-beesa-amber">
                    {ROLE_LABELS[scope]} · {branchLabel}
                  </p>
                </div>
                {authEnabled && (
                  <div className="p-1.5">
                    <button
                      type="button"
                      role="menuitem"
                      disabled={loggingOut}
                      onClick={() => void handleLogout()}
                      className="flex w-full items-center gap-2 rounded-[2px] px-2.5 py-2 text-left text-xs font-semibold text-rose-700 transition hover:bg-rose-50 disabled:opacity-50"
                    >
                      <LogOut className="h-3.5 w-3.5 shrink-0" strokeWidth={1.7} />
                      <span>{loggingOut ? 'Keluar...' : 'Keluar'}</span>
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Body Row: Collapsible Sidebar + Docked Bee Assistant + Shifting Main Content */}
      <div className="flex min-h-0 flex-1">
        {/* Zone 1: Desktop Collapsible Left Rail */}
        <aside
          className={`relative hidden shrink-0 border-r border-beesa-slate bg-beesa-slate-deep text-white transition-all duration-200 lg:block ${
            sidebarCollapsed ? 'w-[72px]' : 'w-64'
          }`}
        >
          <div className="sticky top-16 flex h-[calc(100vh-4rem)] flex-col">
            <div className="flex-1 overflow-y-auto py-5">
              {renderNavItems(false, sidebarCollapsed)}
            </div>

            <div
              title="Pembaruan Otomatis Aktif"
              className={`shrink-0 border-t border-beesa-slate py-3 text-[11px] font-medium text-slate-300 ${
                sidebarCollapsed ? 'flex items-center justify-center px-0' : 'flex items-center gap-2 px-4'
              }`}
            >
              <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-400" />
              {!sidebarCollapsed && (
                <span className="truncate">Pembaruan Otomatis Aktif</span>
              )}
            </div>

            <button
              type="button"
              onClick={() => setSidebarCollapsed((prev) => !prev)}
              aria-label={sidebarCollapsed ? 'Buka sidebar' : 'Tutup sidebar'}
              title={sidebarCollapsed ? 'Buka sidebar' : 'Tutup sidebar'}
              className="absolute -right-3 top-1/2 z-20 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-full border border-beesa-border bg-beesa-surface text-beesa-ink shadow-sm transition hover:border-beesa-amber hover:text-beesa-amber"
            >
              <ChevronLeft
                className={`h-3.5 w-3.5 transition-transform duration-200 ${
                  sidebarCollapsed ? 'rotate-180' : ''
                }`}
                strokeWidth={2}
              />
            </button>
          </div>
        </aside>

        {/* Zone 2: Smooth Animated Docked Resizable Bee Assistant Panel (Desktop) */}
        <aside
          aria-hidden={!assistantOpen}
          style={{ width: assistantOpen ? `${assistantWidth}px` : '0px' }}
          className={`sticky top-16 hidden h-[calc(100vh-4rem)] shrink-0 self-start overflow-hidden lg:block ${
            isDraggingAssistant ? '' : 'transition-[width] duration-200 ease-out'
          }`}
        >
          <div
            style={{ width: `${assistantWidth}px` }}
            className={`flex h-full flex-col overflow-hidden border-r border-amber-200/80 bg-[#FFFDF9] ${
              isDraggingAssistant
                ? ''
                : 'transition-[transform,opacity] duration-200 ease-out'
            } ${
              assistantOpen
                ? 'translate-x-0 opacity-100'
                : 'pointer-events-none -translate-x-6 opacity-0'
            }`}
          >
            {assistantMounted && isDesktop && (
              <AnalyticsChatPage
                scopeContext={scopeContext}
                userName={displayName}
                panelWidth={assistantWidth}
                onClose={() => setAssistantOpen(false)}
              />
            )}
          </div>
        </aside>
        <div
          role="separator"
          aria-orientation="vertical"
          aria-hidden={!assistantOpen}
          aria-label="Geser lebar Bee Assistant"
          title="Tarik kiri / kanan untuk atur lebar Bee Assistant"
          onMouseDown={handleStartResizeAssistant}
          className={`group sticky top-16 z-20 hidden h-[calc(100vh-4rem)] shrink-0 cursor-col-resize items-center justify-center self-start transition-all duration-200 ease-out lg:flex ${
            !assistantOpen
              ? 'pointer-events-none w-0 opacity-0'
              : isDraggingAssistant
                ? 'w-1.5 bg-beesa-amber opacity-100'
                : 'w-1.5 bg-beesa-border/80 opacity-100 hover:bg-beesa-amber'
          }`}
        >
          <span className="h-10 w-1 rounded-full bg-slate-400 group-hover:bg-white" />
          {isDraggingAssistant && assistantOpen && (
            <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 whitespace-nowrap rounded-[2px] bg-beesa-slate-deep px-2 py-0.5 text-[11px] font-semibold tabular-nums text-white shadow-md">
              {assistantWidth}px
            </span>
          )}
        </div>

        {/* Mobile Bee Assistant Smooth Slide-Over Drawer */}
        <div
          aria-hidden={!assistantOpen}
          className={`fixed inset-0 top-16 z-30 flex transition-opacity duration-200 ease-out lg:hidden ${
            assistantOpen
              ? 'pointer-events-auto opacity-100'
              : 'pointer-events-none opacity-0'
          }`}
        >
          <div
            className={`flex h-full w-full max-w-[420px] flex-col overflow-hidden border-r border-amber-200/80 bg-[#FFFDF9] shadow-xl transition-transform duration-200 ease-out ${
              assistantOpen ? 'translate-x-0' : '-translate-x-full'
            }`}
          >
            {assistantMounted && !isDesktop && (
              <AnalyticsChatPage
                scopeContext={scopeContext}
                userName={displayName}
                onClose={() => setAssistantOpen(false)}
              />
            )}
          </div>
          <div
            className="flex-1 bg-beesa-slate-deep/50"
            onClick={() => setAssistantOpen(false)}
          />
        </div>

        {/* Mobile Collapsible Navigation Drawer */}
        {sidebarOpen && (
          <div className="fixed inset-0 z-40 flex lg:hidden">
            <div
              className="fixed inset-0 bg-beesa-slate-deep/70"
              onClick={() => setSidebarOpen(false)}
            />
            <aside className="relative z-50 flex w-72 max-w-[85vw] flex-col border-r border-beesa-slate bg-beesa-slate-deep text-white">
              <div className="flex h-16 items-center justify-between border-b border-beesa-slate bg-beesa-slate-deep px-4 text-white">
                <div className="inline-flex items-center gap-2">
                  <img
                    src="/beesa/logo.webp"
                    alt="Beesa"
                    className="block h-9 w-9 shrink-0 object-contain"
                  />
                  <span className="font-brand text-[20px] font-normal leading-none tracking-[0.04em] text-white">
                    Beesa<span className="text-beesa-amber-bright">.</span>
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setSidebarOpen(false)}
                  aria-label="Tutup menu"
                  className="rounded-[2px] border border-beesa-slate-soft p-1.5 text-slate-200 hover:bg-beesa-slate hover:text-white"
                >
                  <X className="h-4 w-4" strokeWidth={1.8} />
                </button>
              </div>
              <div className="flex-1 overflow-y-auto py-5">{renderNavItems(true, false)}</div>
              <div className="flex shrink-0 items-center gap-2 border-t border-beesa-slate px-4 py-3 text-[11px] font-medium text-slate-300">
                <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-400" />
                <span className="truncate">Pembaruan Otomatis Aktif</span>
              </div>
            </aside>
          </div>
        )}

        {/* Zone 3: Shifting Main Page Surface */}
        <main ref={mainPaneRef} className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {activePage === 'dashboard' && (
            <OpsDashboardPage
              scopeContext={scopeContext}
              containerWidth={mainPaneWidth}
              onNavigate={(target) => {
                if (isPageAllowedForRole(target, scope)) {
                  setActivePage(target);
                }
              }}
            />
          )}
          {activePage === 'orders' && <OrdersManagementPage scopeContext={scopeContext} />}
          {activePage === 'inventory' && <ProductsInventoryPage scopeContext={scopeContext} />}
          {activePage === 'chat' && <CustomerChatPage scopeContext={scopeContext} />}
          {activePage === 'ingest' && <IngestPage scopeContext={scopeContext} />}
          {activePage === 'approval' && <ApprovalPage scopeContext={scopeContext} />}
          {activePage === 'users' && (
            <UserManagementPage
              scopeContext={scopeContext}
              currentUserId={currentUser.id}
              authEnabled={authEnabled}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
