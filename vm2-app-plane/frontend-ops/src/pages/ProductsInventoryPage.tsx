import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowUp,
  Box,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Layers,
  Package,
  PackagePlus,
  Plus,
  RefreshCw,
  Save,
  Search,
  ShieldAlert,
  Trash2,
  Wallet,
  X,
} from 'lucide-react';
import {
  canManageStore,
  createStoreProduct,
  fetchStoreProducts,
  fetchStoreSummary,
  findSellerByBranch,
  formatIDR,
  KOPI_BARA_BRANCHES,
  KOPI_BARA_CATEGORIES,
  ScopeContext,
  ShopProduct,
  StoreSummaryResponse,
  updateStoreProduct,
} from '../services/api';
import { productFallbackSvg } from '../services/shopApi';

interface ProductsInventoryPageProps {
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

interface MasterProductRow {
  key: string;
  name: string;
  category: string;
  sampleSku: string;
  isCore: boolean;
  price: number;
  originalPrice: number | null;
  totalStock: number;
  minBranchStock: number;
  totalSold: number;
  imageUrl: string;
  branches: string[];
  branchStocks: Record<string, number>;
  lowStockBranches: { code: string; stock: number }[];
  allActive: boolean;
  anyActive: boolean;
}

const PRODUCT_PAGE_SIZE = 200;

const BRANCH_SHORT: Record<string, string> = {
  Jakarta: 'JKT',
  Bandung: 'BDG',
  Surabaya: 'SBY',
  Medan: 'MDN',
  Makassar: 'MKS',
};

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
    if (a.stock !== b.stock) return a.stock - b.stock;
    if (a.sold_count !== b.sold_count) return b.sold_count - a.sold_count;
    return a.name.localeCompare(b.name, 'id');
  });
}

function formatNumber(val: number): string {
  return new Intl.NumberFormat('id-ID').format(val);
}

export const ProductsInventoryPage: React.FC<ProductsInventoryPageProps> = ({
  scopeContext,
}) => {
  const allowed = canManageStore(scopeContext.scope);
  const isExecutive = scopeContext.scope === 'executive';

  const [activeTab, setActiveTab] = useState<'catalog' | 'stock'>('catalog');
  const [execSellerFilter, setExecSellerFilter] = useState<string>('ALL');
  const activeSellerId = isExecutive
    ? execSellerFilter === 'ALL'
      ? undefined
      : execSellerFilter
    : findSellerByBranch(scopeContext.branchId)?.sellerId;

  const [summary, setSummary] = useState<StoreSummaryResponse | null>(null);
  const [products, setProducts] = useState<ShopProduct[]>([]);
  const [productsTotal, setProductsTotal] = useState(0);
  const [productsOffset, setProductsOffset] = useState(0);
  const [productQuery, setProductQuery] = useState('');
  const [debouncedProductQuery, setDebouncedProductQuery] = useState('');
  const [productCategory, setProductCategory] = useState<string>('ALL');
  const [catalogStatusFilter, setCatalogStatusFilter] = useState<'ALL' | 'ACTIVE' | 'INACTIVE'>('ALL');
  const [stockStatusFilter, setStockStatusFilter] = useState<'ALL' | 'LOW' | 'SAFE'>('ALL');

  const [stockDrafts, setStockDrafts] = useState<Record<string, string>>({});
  const [busyProductId, setBusyProductId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastBanner | null>(null);

  const summarySeqRef = useRef(0);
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
      // Keep existing summary on transient error
    }
  }, [activeSellerId, allowed, scopeContext]);

  const loadAll = useCallback(async () => {
    const sumReqId = ++summarySeqRef.current;
    const prodReqId = ++productsSeqRef.current;

    if (!allowed) {
      setSummary(null);
      setProducts([]);
      setProductsTotal(0);
      setStockDrafts({});
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const [summaryRes, productsRes] = await Promise.all([
        fetchStoreSummary(scopeContext, activeSellerId),
        fetchStoreProducts(scopeContext, {
          q: debouncedProductQuery || undefined,
          category: productCategory === 'ALL' ? undefined : productCategory,
          seller_id: activeSellerId,
          include_inactive: true,
          limit: PRODUCT_PAGE_SIZE,
          offset: productsOffset,
        }),
      ]);
      if (sumReqId === summarySeqRef.current) {
        setSummary(summaryRes);
      }
      if (prodReqId === productsSeqRef.current) {
        setProducts(sortLowStockFirst(productsRes.items));
        setProductsTotal(productsRes.total);

        const nextDrafts: Record<string, string> = {};
        for (const prod of productsRes.items) {
          nextDrafts[prod.id] = String(prod.stock);
        }
        setStockDrafts(nextDrafts);
      }
    } catch (err) {
      if (prodReqId === productsSeqRef.current) {
        setError(
          err instanceof Error ? err.message : 'Gagal memuat katalog produk & stok.'
        );
      }
    } finally {
      if (prodReqId === productsSeqRef.current) {
        setLoading(false);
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

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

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
        message: `Stok ${updated.name} (${updated.id}) diperbarui menjadi ${updated.stock} unit.`,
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
            message: 'Atribut harus berupa objek key-value yang valid.',
          });
          return;
        }
        specsObj = parsed as Record<string, string | number | boolean>;
      } catch {
        setToast({ type: 'error', message: 'Format objek atribut produk tidak valid.' });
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

  // Master Catalog Grouping (merges same product across Kopibara branches)
  const masterRows = useMemo(() => {
    const map = new Map<string, MasterProductRow>();
    for (const p of products) {
      const key = `${p.name}::${p.category}`;
      const branchCode = BRANCH_SHORT[p.kota] || p.kota.slice(0, 3).toUpperCase();
      const existing = map.get(key);
      if (!existing) {
        map.set(key, {
          key,
          name: p.name,
          category: p.category,
          sampleSku: p.id,
          isCore: p.is_core,
          price: p.price,
          originalPrice: p.original_price ?? null,
          totalStock: p.stock,
          minBranchStock: p.stock,
          totalSold: p.sold_count,
          imageUrl: p.image_url || '',
          branches: [branchCode],
          branchStocks: { [branchCode]: p.stock },
          lowStockBranches: [],
          allActive: p.is_active,
          anyActive: p.is_active,
        });
      } else {
        existing.totalStock += p.stock;
        existing.minBranchStock = Math.min(existing.minBranchStock, p.stock);
        existing.totalSold += p.sold_count;
        if (!existing.branches.includes(branchCode)) {
          existing.branches.push(branchCode);
          existing.branchStocks[branchCode] = p.stock;
        } else {
          existing.branchStocks[branchCode] = Math.min(
            existing.branchStocks[branchCode],
            p.stock
          );
        }
        existing.allActive = existing.allActive && p.is_active;
        existing.anyActive = existing.anyActive || p.is_active;
      }
    }
    const list = Array.from(map.values())
      .map((row) => ({
        ...row,
        lowStockBranches: Object.entries(row.branchStocks)
          .filter(([, stock]) => stock <= 5)
          .map(([code, stock]) => ({ code, stock }))
          .sort((a, b) => a.stock - b.stock || a.code.localeCompare(b.code)),
      }))
      .sort((a, b) => {
        if (a.totalStock !== b.totalStock) return a.totalStock - b.totalStock;
        if (a.minBranchStock !== b.minBranchStock) return a.minBranchStock - b.minBranchStock;
        if (a.totalSold !== b.totalSold) return b.totalSold - a.totalSold;
        return a.name.localeCompare(b.name, 'id');
      });
    if (catalogStatusFilter === 'ACTIVE') return list.filter((r) => r.anyActive);
    if (catalogStatusFilter === 'INACTIVE') return list.filter((r) => !r.allActive);
    return list;
  }, [catalogStatusFilter, products]);

  const branchStockRows = useMemo(() => {
    if (stockStatusFilter === 'LOW') return products.filter((p) => p.stock <= 5);
    if (stockStatusFilter === 'SAFE') return products.filter((p) => p.stock > 5);
    return products;
  }, [products, stockStatusFilter]);

  if (!allowed) {
    return (
      <div className="space-y-6">
        <h1 className="text-[22px] font-semibold tracking-tight text-beesa-ink sm:text-[24px]">
          Produk &amp; Stok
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
              Peran Analis Regional tidak memiliki akses untuk mengubah katalog atau stok produk cabang.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const stats = summary?.stats;
  const fallbackStockValue = products.reduce(
    (sum, p) => sum + (p.is_active ? p.stock * p.price : 0),
    0
  );
  const fallbackStockUnits = products.reduce(
    (sum, p) => sum + (p.is_active ? p.stock : 0),
    0
  );

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[24px]">
            Produk &amp; Stok
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isExecutive && (
            <select
              aria-label="Filter Cabang Produk"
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

      {/* 2 Tabs: Katalog Produk Master | Stok per Cabang */}
      <div className="flex flex-wrap gap-6 border-b border-beesa-border text-xs">
        <button
          type="button"
          onClick={() => setActiveTab('catalog')}
          className={`border-b-2 pb-2.5 transition ${
            activeTab === 'catalog'
              ? 'border-beesa-slate-deep font-semibold text-beesa-ink'
              : 'border-transparent text-beesa-muted hover:text-beesa-ink'
          }`}
        >
          Katalog Produk Master ({masterRows.length} Sajian &middot;{' '}
          {stats?.total_products ?? productsTotal} SKU)
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('stock')}
          className={`border-b-2 pb-2.5 transition ${
            activeTab === 'stock'
              ? 'border-beesa-slate-deep font-semibold text-beesa-ink'
              : 'border-transparent text-beesa-muted hover:text-beesa-ink'
          }`}
        >
          Stok per Cabang ({stats?.low_stock_products ?? 0} Menipis)
        </button>
      </div>

      {/* KPI Bar per Active Tab */}
      {activeTab === 'catalog' ? (
        <div className="grid grid-cols-1 divide-y divide-beesa-border rounded-[2px] border border-beesa-border bg-beesa-surface sm:grid-cols-2 sm:divide-x sm:divide-y-0 lg:grid-cols-4">
          <div className="p-4">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Total SKU Cabang</span>
              <Package className="h-4 w-4 text-beesa-slate" strokeWidth={1.7} />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
              {stats ? stats.total_products : '...'}
            </p>
          </div>
          <div className="p-4">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Produk Aktif</span>
              <Box className="h-4 w-4 text-beesa-teal" strokeWidth={1.7} />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ok tabular-nums">
              {stats ? `${stats.active_products} / ${stats.total_products}` : '...'}
            </p>
          </div>
          <div className="p-4">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Kategori</span>
              <Layers className="h-4 w-4 text-beesa-slate" strokeWidth={1.7} />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
              {stats?.total_categories ?? KOPI_BARA_CATEGORIES.length}
            </p>
          </div>
          <div
            className={`p-4 ${
              (stats?.low_stock_products ?? 0) > 0 ? 'bg-beesa-amber-soft' : ''
            }`}
          >
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Stok Menipis (&le; 5)</span>
              <AlertTriangle
                className={`h-4 w-4 ${
                  (stats?.low_stock_products ?? 0) > 0
                    ? 'text-beesa-amber'
                    : 'text-beesa-muted'
                }`}
                strokeWidth={1.7}
              />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-amber-hover tabular-nums">
              {stats ? `${stats.low_stock_products} SKU` : '...'}
            </p>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 divide-y divide-beesa-border rounded-[2px] border border-beesa-border bg-beesa-surface sm:grid-cols-2 sm:divide-x sm:divide-y-0 lg:grid-cols-4">
          <div className="p-4">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Total Nilai Stok</span>
              <Wallet className="h-4 w-4 text-beesa-amber" strokeWidth={1.7} />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
              {stats
                ? formatIDR(stats.total_stock_value ?? fallbackStockValue)
                : '...'}
            </p>
          </div>
          <div className="p-4">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Total Item Fisik</span>
              <Box className="h-4 w-4 text-beesa-teal" strokeWidth={1.7} />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
              {stats
                ? `${formatNumber(stats.total_stock_units ?? fallbackStockUnits)} Unit`
                : '...'}
            </p>
          </div>
          <div
            className={`p-4 ${
              (stats?.low_stock_products ?? 0) > 0 ? 'bg-beesa-amber-soft' : ''
            }`}
          >
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Stok Menipis (&le; 5)</span>
              <AlertTriangle className="h-4 w-4 text-beesa-amber" strokeWidth={1.7} />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-amber-hover tabular-nums">
              {stats ? `${stats.low_stock_products} SKU` : '...'}
            </p>
          </div>
          <div className="p-4">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
              <span>Stok Habis (0)</span>
              <AlertCircle className="h-4 w-4 text-beesa-muted" strokeWidth={1.7} />
            </div>
            <p className="mt-2.5 text-[22px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
              {stats ? `${stats.zero_stock_products ?? 0} SKU` : '...'}
            </p>
          </div>
        </div>
      )}

      {/* Search + Filters */}
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="relative min-w-[220px] flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-beesa-muted"
            strokeWidth={1.7}
          />
          <input
            type="text"
            value={productQuery}
            onChange={(e) => setProductQuery(e.target.value)}
            placeholder="Cari nama produk, SKU, atau atribut..."
            aria-label="Cari produk"
            className="w-full rounded-[2px] border border-beesa-border bg-beesa-surface py-1.5 pl-8 pr-3 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
          />
        </div>

        <select
          aria-label="Filter Kategori Produk"
          value={productCategory}
          onChange={(e) => {
            setProductsOffset(0);
            setProductCategory(e.target.value);
          }}
          className="h-8 rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none"
        >
          <option value="ALL">Semua Kategori</option>
          {KOPI_BARA_CATEGORIES.map((cat) => (
            <option key={cat} value={cat}>
              {cat}
            </option>
          ))}
        </select>

        {activeTab === 'catalog' ? (
          <select
            aria-label="Filter Status Produk"
            value={catalogStatusFilter}
            onChange={(e) =>
              setCatalogStatusFilter(e.target.value as 'ALL' | 'ACTIVE' | 'INACTIVE')
            }
            className="h-8 rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none"
          >
            <option value="ALL">Status: Semua</option>
            <option value="ACTIVE">Aktif</option>
            <option value="INACTIVE">Memiliki Nonaktif</option>
          </select>
        ) : (
          <select
            aria-label="Filter Status Stok"
            value={stockStatusFilter}
            onChange={(e) =>
              setStockStatusFilter(e.target.value as 'ALL' | 'LOW' | 'SAFE')
            }
            className="h-8 rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none"
          >
            <option value="ALL">Status Stok: Semua</option>
            <option value="LOW">Menipis (&le; 5)</option>
            <option value="SAFE">Aman (&gt; 5)</option>
          </select>
        )}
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

      {/* Tab 1: Katalog Produk Master */}
      {activeTab === 'catalog' ? (
        <section className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-[13px]">
              <thead className="bg-beesa-surface-alt text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
                <tr>
                  <th className="border-b border-beesa-border px-4 py-3">Foto &amp; Produk</th>
                  <th className="border-b border-beesa-border px-4 py-3">Contoh SKU</th>
                  <th className="border-b border-beesa-border px-4 py-3">Kategori</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Harga Jual</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">
                    <span className="inline-flex items-center justify-end gap-1 text-beesa-amber-hover">
                      <span>Stok Total</span>
                      <ArrowUp className="h-3.5 w-3.5" strokeWidth={2.2} aria-hidden="true" />
                    </span>
                  </th>
                  <th className="border-b border-beesa-border px-4 py-3">Kanal Cabang</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Terjual</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-beesa-border">
                {loading && products.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-8 text-center text-xs text-beesa-muted">
                      Memuat katalog produk master...
                    </td>
                  </tr>
                ) : masterRows.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-8 text-center text-xs text-beesa-muted">
                      Tidak ada produk master yang cocok dengan filter ini.
                    </td>
                  </tr>
                ) : (
                  masterRows.map((row) => {
                    const isOutOfStock = row.totalStock === 0;
                    const isTotalLow = row.totalStock <= 5;
                    const lowBranchCount = row.lowStockBranches.length;
                    const hasLowStock = isTotalLow || lowBranchCount > 0;
                    const isMultiBranch = row.branches.length > 1;
                    return (
                    <tr
                      key={row.key}
                      className={
                        isOutOfStock
                          ? 'bg-rose-50/75 shadow-[inset_3px_0_0_0_#E11D48]'
                          : hasLowStock && isTotalLow
                            ? 'bg-beesa-amber-soft/75 shadow-[inset_3px_0_0_0_#D97706]'
                            : hasLowStock
                              ? 'bg-beesa-amber-soft/55 shadow-[inset_3px_0_0_0_#D97706]'
                              : 'hover:bg-beesa-surface-alt/60'
                      }
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          <img
                            src={
                              row.imageUrl ||
                              productFallbackSvg(row.name, row.category)
                            }
                            alt={row.name}
                            onError={(e) => {
                              e.currentTarget.src = productFallbackSvg(
                                row.name,
                                row.category
                              );
                            }}
                            className="h-10 w-10 shrink-0 rounded-[2px] border border-beesa-border object-cover"
                          />
                          <div>
                            <div className="font-semibold text-beesa-ink">{row.name}</div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-1">
                              <span
                                className={`inline-block rounded-[2px] px-1.5 py-0.5 text-xs font-semibold ${
                                  row.isCore
                                    ? 'bg-beesa-surface-alt text-beesa-ink'
                                    : 'bg-beesa-teal-soft text-beesa-teal'
                                }`}
                              >
                                {row.isCore ? 'Menu Utama' : 'Alat Seduh'}
                              </span>
                              {isOutOfStock ? (
                                <span className="rounded-[2px] bg-rose-600 px-1.5 py-0.5 text-xs font-bold uppercase text-white">
                                  Habis
                                </span>
                              ) : hasLowStock && isMultiBranch && !isTotalLow ? (
                                <span className="rounded-[2px] bg-beesa-amber px-1.5 py-0.5 text-xs font-bold uppercase text-white">
                                  {lowBranchCount} Cabang Menipis
                                </span>
                              ) : hasLowStock ? (
                                <span className="rounded-[2px] bg-beesa-amber px-1.5 py-0.5 text-xs font-bold uppercase text-white">
                                  Menipis
                                </span>
                              ) : null}
                            </div>
                          </div>
                        </div>
                      </td>

                      <td className="px-4 py-3 font-mono text-xs text-beesa-muted">
                        {row.sampleSku}
                      </td>

                      <td className="px-4 py-3 text-xs text-beesa-muted">
                        {row.category}
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right text-xs tabular-nums">
                        <div className="font-bold text-beesa-ink">
                          {formatIDR(row.price)}
                        </div>
                        {row.originalPrice && (
                          <div className="text-beesa-muted line-through">
                            {formatIDR(row.originalPrice)}
                          </div>
                        )}
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right text-xs tabular-nums">
                        {isOutOfStock ? (
                          <span className="inline-flex items-center justify-end gap-1 font-bold text-rose-700">
                            <AlertCircle className="h-3.5 w-3.5 shrink-0" strokeWidth={2} />
                            <span>{formatNumber(row.totalStock)} unit</span>
                          </span>
                        ) : hasLowStock ? (
                          <span className="inline-flex items-center justify-end gap-1 font-bold text-beesa-amber-hover">
                            <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-beesa-amber" strokeWidth={2} />
                            <span>{formatNumber(row.totalStock)} unit</span>
                          </span>
                        ) : (
                          <span className="font-semibold text-beesa-ink">
                            {formatNumber(row.totalStock)} unit
                          </span>
                        )}
                      </td>

                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {[...row.branches].sort().map((br) => {
                            const brStock = row.branchStocks[br];
                            const isBrOut = brStock === 0;
                            const isBrLow = brStock <= 5;
                            return (
                              <span
                                key={br}
                                className={`rounded-[2px] border px-1.5 py-0.5 text-xs ${
                                  isBrOut
                                    ? 'border-rose-300 bg-rose-50 font-semibold text-rose-700'
                                    : isBrLow
                                      ? 'border-beesa-amber/50 bg-beesa-amber-soft font-semibold text-beesa-amber-hover'
                                      : 'border-beesa-border bg-beesa-surface-alt font-medium text-beesa-ink'
                                }`}
                              >
                                {isBrOut
                                  ? isMultiBranch
                                    ? `${br} · 0`
                                    : br
                                  : isBrLow
                                    ? isMultiBranch
                                      ? `${br} · ${brStock}`
                                      : br
                                    : br}
                              </span>
                            );
                          })}
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right text-xs tabular-nums text-beesa-muted">
                        {formatNumber(row.totalSold)} unit
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right text-xs">
                        <span
                          className={`rounded-[2px] px-2 py-0.5 font-bold uppercase ${
                            row.allActive
                              ? 'bg-beesa-ok-soft text-beesa-ok'
                              : row.anyActive
                                ? 'bg-beesa-amber-soft text-beesa-amber-hover'
                                : 'bg-beesa-surface-alt text-beesa-muted'
                          }`}
                        >
                          {row.allActive
                            ? 'Aktif'
                            : row.anyActive
                              ? 'Sebagian'
                              : 'Nonaktif'}
                        </span>
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : (
        /* Tab 2: Stok per Cabang (Auto-sorted low stock first + Edit Stok Cepat) */
        <section className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface">
          <div className="border-b border-beesa-border bg-beesa-surface-alt/60 px-4 py-2.5 text-xs text-beesa-muted">
            Produk diurutkan dari stok terkecil ke terbesar; stok &le; 5 unit ditandai otomatis di urutan paling atas.
          </div>

          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-[13px]">
              <thead className="bg-beesa-surface-alt text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
                <tr>
                  <th className="border-b border-beesa-border px-4 py-3">SKU &amp; Produk</th>
                  <th className="border-b border-beesa-border px-4 py-3">Cabang &amp; Kategori</th>
                  <th className="border-b border-beesa-border px-4 py-3">Atribut Produk</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Harga</th>
                  <th className="border-b border-beesa-border px-4 py-3">Edit Stok Cepat</th>
                  <th className="border-b border-beesa-border px-4 py-3">Batas Min</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-beesa-border">
                {loading && branchStockRows.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-8 text-center text-xs text-beesa-muted">
                      Memuat stok cabang...
                    </td>
                  </tr>
                ) : branchStockRows.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-8 text-center text-xs text-beesa-muted">
                      Tidak ada produk yang cocok dengan filter ini.
                    </td>
                  </tr>
                ) : (
                  branchStockRows.map((product) => {
                    const isOutOfStock = product.stock === 0;
                    const isLowStock = product.stock <= 5;
                    const isBusy = busyProductId === product.id;
                    const specEntries = Object.entries(product.specs || {});
                    return (
                      <tr
                        key={product.id}
                        className={
                          isOutOfStock
                            ? 'bg-rose-50/75 shadow-[inset_3px_0_0_0_#E11D48]'
                            : isLowStock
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
                              className="h-10 w-10 shrink-0 rounded-[2px] border border-beesa-border object-cover"
                            />
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-mono text-xs text-beesa-muted">
                                  {product.id}
                                </span>
                                {isOutOfStock ? (
                                  <span className="rounded-[2px] bg-rose-600 px-1.5 py-0.5 text-xs font-bold uppercase text-white">
                                    Habis
                                  </span>
                                ) : isLowStock ? (
                                  <span className="rounded-[2px] bg-beesa-amber px-1.5 py-0.5 text-xs font-bold uppercase text-white">
                                    Menipis
                                  </span>
                                ) : null}
                              </div>
                              <div className="mt-0.5 font-semibold text-beesa-ink">
                                {product.name}
                              </div>
                              <div className="text-xs text-beesa-muted tabular-nums">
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
                            <div className="flex max-w-[240px] flex-wrap gap-1">
                              {specEntries.map(([k, v]) => (
                                <span
                                  key={k}
                                  className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-1.5 py-0.5 text-xs text-beesa-ink"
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
                            <div className="text-beesa-muted line-through">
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

                        <td className="whitespace-nowrap px-4 py-3 text-xs text-beesa-muted">
                          &le; 5 unit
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
                Menampilkan {productsOffset + 1}&ndash;
                {Math.min(productsOffset + products.length, productsTotal)} dari{' '}
                <strong className="text-beesa-ink">{productsTotal}</strong> sajian
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={productsOffset === 0 || loading}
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
                  disabled={productsOffset + PRODUCT_PAGE_SIZE >= productsTotal || loading}
                  onClick={() =>
                    setProductsOffset((prev) => prev + PRODUCT_PAGE_SIZE)
                  }
                  className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:opacity-40"
                >
                  <span>Berikutnya</span>
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Preserved Full Modal: + Tambah Produk Baru */}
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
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

              <div className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-beesa-ink">Atribut Produk</span>
                  <div className="inline-flex rounded-[2px] border border-beesa-border bg-beesa-surface p-0.5 text-xs">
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
                            setSpecPairs((prev) => prev.filter((p) => p.id !== pair.id))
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
