import type {
  ChatAttachment,
  ShopChatMessage,
  ShopChatThread,
  ShopOrder,
  ShopOrderItem,
  ShopProduct,
} from './shopApi';

export type {
  ChatAttachment,
  ShopChatMessage,
  ShopChatThread,
  ShopOrder,
  ShopOrderItem,
  ShopProduct,
};

export type UserScopeRole = 'executive' | 'supervisor' | 'regional' | 'operator';
export type ApprovalStatus = 'PENDING' | 'APPROVED' | 'REJECTED';

export const SCOPE_ROLES: UserScopeRole[] = [
  'executive',
  'supervisor',
  'regional',
  'operator',
];

export const BRANCH_OPTIONS = [
  'ALL',
  'Jakarta',
  'Bandung',
  'Surabaya',
  'Medan',
  'Makassar',
] as const;

export interface KopiBaraBranchInfo {
  sellerId: string;
  prefix: string;
  name: string;
  kota: string;
}

export const KOPI_BARA_BRANCHES: readonly KopiBaraBranchInfo[] = [
  { sellerId: 'kopibara-jakarta', prefix: 'JKT', name: 'Kopibara Jakarta', kota: 'Jakarta' },
  { sellerId: 'kopibara-bandung', prefix: 'BDG', name: 'Kopibara Bandung', kota: 'Bandung' },
  { sellerId: 'kopibara-surabaya', prefix: 'SBY', name: 'Kopibara Surabaya', kota: 'Surabaya' },
  { sellerId: 'kopibara-medan', prefix: 'MDN', name: 'Kopibara Medan', kota: 'Medan' },
  { sellerId: 'kopibara-makassar', prefix: 'MKS', name: 'Kopibara Makassar', kota: 'Makassar' },
];

export const KOPI_BARA_CATEGORIES = [
  'Kopi & Teh',
  'Bahan Minuman',
  'Siap Minum',
  'Alat Seduh',
] as const;

export interface KopiBaraProductPreset {
  code: string;
  name: string;
  price: number;
  category: string;
  isCore: boolean;
}

export const KOPI_BARA_PRODUCT_PRESETS: readonly KopiBaraProductPreset[] = [
  { code: 'ARB', name: 'Kopi Arabika 250g', price: 85000, category: 'Kopi & Teh', isCore: true },
  { code: 'ROB', name: 'Kopi Robusta 250g', price: 65000, category: 'Kopi & Teh', isCore: true },
  { code: 'TEH', name: 'Teh Melati 100g', price: 32000, category: 'Kopi & Teh', isCore: true },
  { code: 'COK', name: 'Cokelat Bubuk 200g', price: 48000, category: 'Bahan Minuman', isCore: true },
  { code: 'ARN', name: 'Gula Aren Cair 500ml', price: 38000, category: 'Bahan Minuman', isCore: true },
  { code: 'OAT', name: 'Susu Oat 1L', price: 55000, category: 'Bahan Minuman', isCore: true },
  { code: 'SRP', name: 'Sirup Vanila 600ml', price: 62000, category: 'Bahan Minuman', isCore: true },
  { code: 'CLD', name: 'Cold Brew Botol 250ml', price: 28000, category: 'Siap Minum', isCore: true },
  { code: 'V60', name: 'V60 Glass Dripper 02', price: 115000, category: 'Alat Seduh', isCore: false },
  { code: 'FRP', name: 'French Press 600ml', price: 145000, category: 'Alat Seduh', isCore: false },
  { code: 'FLT', name: 'Kertas Filter V60 (100 lbr)', price: 35000, category: 'Alat Seduh', isCore: false },
  { code: 'TMB', name: 'Tumbler Kopibara Insulated 500ml', price: 185000, category: 'Alat Seduh', isCore: false },
];

export function findSellerByBranch(kota: string): KopiBaraBranchInfo | undefined {
  const norm = kota.trim().toLowerCase();
  return KOPI_BARA_BRANCHES.find((b) => b.kota.toLowerCase() === norm);
}

export function formatIDR(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '-';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return new Intl.NumberFormat('id-ID', {
    style: 'currency',
    currency: 'IDR',
    maximumFractionDigits: 0,
  }).format(num);
}

export function formatDateTime(ts?: string | null): string {
  if (!ts) return '-';
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return ts;
  return date.toLocaleString('id-ID', {
    dateStyle: 'medium',
    timeStyle: 'short',
  });
}

export interface ScopeContext {
  scope: UserScopeRole;
  branchId: string;
  email?: string;
  name?: string;
}

export function canIngest(role: UserScopeRole): boolean {
  return role === 'operator' || role === 'supervisor' || role === 'executive';
}

export function canViewApprovals(role: UserScopeRole): boolean {
  return role === 'operator' || role === 'supervisor' || role === 'executive';
}

export function canApprove(role: UserScopeRole): boolean {
  return role === 'supervisor' || role === 'executive';
}

export function canBulkApprove(role: UserScopeRole): boolean {
  return role === 'executive' || role === 'supervisor';
}

export function canManageStore(role: UserScopeRole): boolean {
  return role !== 'regional';
}

export function canManageUsers(role: UserScopeRole): boolean {
  return role === 'executive';
}

export interface AuthUser {
  id: number;
  email: string;
  name: string;
  avatar_url: string;
  role: UserScopeRole;
  branch_id: string;
  last_login_at?: string | null;
}

export interface AuthMeResponse {
  authenticated: boolean;
  auth_enabled: boolean;
  user: AuthUser;
}

export interface ManagedUser {
  id: number;
  email: string;
  name: string;
  avatar_url: string;
  role: UserScopeRole;
  branch_id: string;
  is_active: boolean;
  created_by?: string | null;
  last_login_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreateUserPayload {
  email: string;
  name?: string;
  role: UserScopeRole;
  branch_id: string;
}

export interface UpdateUserPayload {
  name?: string;
  role?: UserScopeRole;
  branch_id?: string;
  is_active?: boolean;
}

export interface TransactionIngestPayload {
  trx_id?: string;
  tanggal: string;
  kota: string;
  produk: string;
  qty: number;
  harga_satuan: number;
  kanal: string;
  source_system?: string;
}

export interface IngestResponse {
  id?: number;
  trx_id?: string;
  approval_status?: ApprovalStatus;
  ingested_at?: string;
  message?: string;
}

export interface CsvRowError {
  row: number;
  reason: string;
}

export interface CsvIngestResponse {
  batch_id?: string;
  inserted_count?: number;
  skipped_count?: number;
  errors?: CsvRowError[];
  airflow_triggered?: boolean;
  airflow_dag_run_id?: string | null;
  message?: string;
}

export interface ApprovalRecord {
  id: number;
  batch_id?: string | null;
  baris?: number | null;
  trx_id?: string | null;
  tanggal?: string | null;
  kota?: string | null;
  produk?: string | null;
  qty?: string | number | null;
  harga_satuan?: string | number | null;
  kanal?: string | null;
  source_system: string;
  approval_status: ApprovalStatus;
  approved_by?: string | null;
  ingested_at: string;
}

export interface ApprovalListResult {
  items: ApprovalRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface BulkApprovalPayload {
  approval_status: 'APPROVED' | 'REJECTED';
  approved_by: string;
  record_ids?: number[];
  batch_id?: string;
  apply_to_all_pending?: boolean;
}

export interface BulkApprovalResponse {
  updated_count: number;
  skipped_conflict_count: number;
  approval_status: string;
  message: string;
}

export interface RegionalPerformanceRow {
  kota: string;
  total_transaksi?: number;
  total_unit: number;
  total_omzet: number;
}

export interface ProductPerformanceRow {
  produk: string;
  total_transaksi?: number;
  total_unit: number;
  total_omzet: number;
}

export interface DailyOmzetRow {
  tanggal: string;
  kota: string;
  produk: string;
  unit: number;
  omzet: number;
}

export interface ChannelSummaryRow {
  kanal: string;
  total_transaksi: number;
  total_unit: number;
  total_omzet: number;
  kontribusi_persen: number;
}

export interface ChannelTrendPoint {
  period_start: string;
  label: string;
  toko: number;
  marketplace: number;
  web: number;
  total: number;
}

export interface LowStockAlertItem {
  id: string;
  name: string;
  seller_name: string;
  kota: string;
  category: string;
  stock: number;
  price: number;
}

export interface DashboardData {
  scope: string;
  branch_id: string;
  total_omzet: number;
  total_unit: number;
  total_transaksi: number;
  avg_order_value: number;
  regional_performance: RegionalPerformanceRow[];
  product_performance: ProductPerformanceRow[];
  daily_omzet: DailyOmzetRow[];
  channel_summary: ChannelSummaryRow[];
  channel_trend: ChannelTrendPoint[];
  low_stock_alerts: LowStockAlertItem[];
  active_kanal?: string | null;
  last_updated_at?: string | null;
}

export interface FreshnessTableStatus {
  tabel: string;
  last_loaded_at: string;
  last_data_date?: string | null;
  max_age_hours: number;
  row_count: number;
  dq_status: string;
  age_hours: number;
  within_sla: boolean;
}

export interface PipelineHealth {
  status: 'healthy' | 'degraded' | 'unhealthy' | string;
  database?: string;
  within_sla?: boolean;
  max_age_hours?: number;
  freshness: FreshnessTableStatus[];
  checked_at?: string | null;
  dq_status?: string;
  last_loaded_at?: string | null;
  age_hours?: number | null;
  detail?: string | null;
}

const RAW_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '/api';
const NORMALIZED_BASE = RAW_BASE_URL.replace(/\/+$/, '');
const OPTIONAL_API_KEY = (
  import.meta.env.VITE_API_KEY as string | undefined
)?.trim();

function buildApiUrl(path: string): string {
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  if (NORMALIZED_BASE === '/api' && cleanPath.startsWith('/api/')) {
    return cleanPath;
  }
  if (NORMALIZED_BASE === '/api' && cleanPath === '/health/pipeline') {
    return '/health/pipeline';
  }
  return `${NORMALIZED_BASE}${cleanPath}`;
}

function buildScopeHeaders(ctx: ScopeContext): Record<string, string> {
  const headers: Record<string, string> = {};
  if (OPTIONAL_API_KEY) {
    headers['X-API-Key'] = OPTIONAL_API_KEY;
    headers['X-User-Scope'] = ctx.scope;
    headers['X-Branch-Id'] = ctx.branchId || 'ALL';
  }
  return headers;
}

let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function getGoogleLoginUrl(): string {
  return buildApiUrl('/api/v1/auth/google/login');
}

async function parseErrorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === 'string') return body.detail;
    if (Array.isArray(body?.detail)) {
      return body.detail
        .map((err: { loc?: string[]; msg?: string }) =>
          `${err.loc?.slice(1).join('.') || 'field'}: ${err.msg || 'invalid'}`
        )
        .join('; ');
    }
    if (typeof body?.message === 'string') return body.message;
  } catch {
    // Fallback to HTTP status text
  }
  return `Request failed (${res.status} ${res.statusText})`;
}

export class ApiRequestError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
  }
}

async function requestJson<T>(
  path: string,
  ctx: ScopeContext,
  init: RequestInit = {}
): Promise<T> {
  const headers = new Headers(init.headers);
  const scopeHeaders = buildScopeHeaders(ctx);
  Object.entries(scopeHeaders).forEach(([k, v]) => headers.set(k, v));

  if (!(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(buildApiUrl(path), {
    ...init,
    credentials: 'same-origin',
    headers,
  });

  if (res.status === 401) {
    unauthorizedHandler?.();
  }

  if (!res.ok) {
    const message = await parseErrorMessage(res);
    throw new ApiRequestError(res.status, message);
  }

  return res.json() as Promise<T>;
}

export async function ingestTransaction(
  payload: TransactionIngestPayload,
  ctx: ScopeContext
): Promise<IngestResponse> {
  return requestJson<IngestResponse>('/api/v1/ingest/transaction', ctx, {
    method: 'POST',
    body: JSON.stringify({
      ...payload,
      source_system: payload.source_system ?? 'frontend-ops',
    }),
  });
}

export async function ingestCsv(
  file: File,
  ctx: ScopeContext
): Promise<CsvIngestResponse> {
  const formData = new FormData();
  formData.append('file', file);

  return requestJson<CsvIngestResponse>('/api/v1/ingest/csv', ctx, {
    method: 'POST',
    body: formData,
  });
}

export async function getApprovals(
  status: ApprovalStatus,
  ctx: ScopeContext,
  options?: { limit?: number; offset?: number }
): Promise<ApprovalListResult> {
  const limit = options?.limit ?? 50;
  const offset = options?.offset ?? 0;
  const params = new URLSearchParams({
    status,
    limit: String(limit),
    offset: String(offset),
  });
  const data = await requestJson<
    | ApprovalRecord[]
    | {
        items?: ApprovalRecord[];
        data?: ApprovalRecord[];
        total?: number;
        limit?: number;
        offset?: number;
      }
  >(`/api/v1/approvals?${params.toString()}`, ctx, {
    method: 'GET',
  });

  if (Array.isArray(data)) {
    return { items: data, total: data.length, limit, offset };
  }
  const items = Array.isArray(data.items)
    ? data.items
    : Array.isArray(data.data)
      ? data.data
      : [];
  return {
    items,
    total: typeof data.total === 'number' ? data.total : items.length,
    limit: typeof data.limit === 'number' ? data.limit : limit,
    offset: typeof data.offset === 'number' ? data.offset : offset,
  };
}

export async function updateApprovalStatus(
  id: number,
  approvalStatus: 'APPROVED' | 'REJECTED',
  approvedBy: string,
  ctx: ScopeContext
): Promise<ApprovalRecord> {
  return requestJson<ApprovalRecord>(`/api/v1/approvals/${id}`, ctx, {
    method: 'PATCH',
    body: JSON.stringify({
      approval_status: approvalStatus,
      approved_by: approvedBy,
    }),
  });
}

export async function bulkUpdateApprovalStatus(
  ctx: ScopeContext,
  payload: BulkApprovalPayload
): Promise<BulkApprovalResponse> {
  return requestJson<BulkApprovalResponse>('/api/v1/approvals/bulk', ctx, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

function aggregateByCity(daily: DailyOmzetRow[]): RegionalPerformanceRow[] {
  const map = new Map<string, RegionalPerformanceRow>();
  for (const row of daily) {
    const key = row.kota || 'Unknown';
    const existing = map.get(key) ?? {
      kota: key,
      total_transaksi: 0,
      total_unit: 0,
      total_omzet: 0,
    };
    existing.total_transaksi = (existing.total_transaksi ?? 0) + 1;
    existing.total_unit += Number(row.unit ?? 0);
    existing.total_omzet += Number(row.omzet ?? 0);
    map.set(key, existing);
  }
  return Array.from(map.values()).sort((a, b) => b.total_omzet - a.total_omzet);
}

function aggregateByProduct(daily: DailyOmzetRow[]): ProductPerformanceRow[] {
  const map = new Map<string, ProductPerformanceRow>();
  for (const row of daily) {
    const key = row.produk || 'Unknown';
    const existing = map.get(key) ?? {
      produk: key,
      total_transaksi: 0,
      total_unit: 0,
      total_omzet: 0,
    };
    existing.total_transaksi = (existing.total_transaksi ?? 0) + 1;
    existing.total_unit += Number(row.unit ?? 0);
    existing.total_omzet += Number(row.omzet ?? 0);
    map.set(key, existing);
  }
  return Array.from(map.values()).sort((a, b) => b.total_omzet - a.total_omzet);
}

export async function getDashboardData(
  ctx: ScopeContext,
  filters?: { startDate?: string; endDate?: string; kota?: string; kanal?: string }
): Promise<DashboardData> {
  const params = new URLSearchParams();
  if (filters?.startDate) params.set('start_date', filters.startDate);
  if (filters?.endDate) params.set('end_date', filters.endDate);
  if (filters?.kota) params.set('kota', filters.kota);
  if (filters?.kanal && filters.kanal !== 'ALL') params.set('kanal', filters.kanal);

  const query = params.toString();
  const path = `/api/v1/dashboard/${ctx.scope}${query ? `?${query}` : ''}`;

  const raw = await requestJson<Record<string, unknown>>(path, ctx, {
    method: 'GET',
  });

  const summary =
    (raw.summary as Record<string, unknown> | undefined) ??
    (raw.kpi as Record<string, unknown> | undefined) ??
    {};
  const executiveKpiList = Array.isArray(raw.executive_kpi)
    ? (raw.executive_kpi as Record<string, unknown>[])
    : [];
  const firstExecKpi = executiveKpiList[0] ?? {};

  const dailyOmzetRaw = Array.isArray(raw.daily_omzet)
    ? (raw.daily_omzet as Record<string, unknown>[])
    : [];
  const dailyOmzet: DailyOmzetRow[] = dailyOmzetRaw.map((r) => ({
    tanggal: String(r.tanggal ?? ''),
    kota: String(r.kota ?? ''),
    produk: String(r.produk ?? ''),
    unit: Number(r.unit ?? r.total_unit ?? 0),
    omzet: Number(r.omzet ?? r.total_omzet ?? 0),
  }));

  const hasRegionalPerf = Array.isArray(raw.regional_performance);
  const regionalRaw = hasRegionalPerf
    ? (raw.regional_performance as Record<string, unknown>[])
    : ((raw.regional_sales as Record<string, unknown>[] | undefined) ??
      (raw.by_kota as Record<string, unknown>[] | undefined) ??
      []);

  const hasProductPerf = Array.isArray(raw.product_performance);
  const productRaw = hasProductPerf
    ? (raw.product_performance as Record<string, unknown>[])
    : ((raw.product_sales as Record<string, unknown>[] | undefined) ??
      (raw.by_produk as Record<string, unknown>[] | undefined) ??
      []);

  const regionalPerformance: RegionalPerformanceRow[] =
    regionalRaw.length > 0
      ? regionalRaw
          .map((r) => ({
            kota: String(r.kota ?? ''),
            total_transaksi: Number(
              r.total_transaksi ?? r.jumlah_transaksi ?? r.trx_count ?? 0
            ),
            total_unit: Number(r.total_unit ?? r.unit ?? 0),
            total_omzet: Number(r.total_omzet ?? r.omzet ?? 0),
          }))
          .sort((a, b) => b.total_omzet - a.total_omzet)
      : hasRegionalPerf
        ? []
        : aggregateByCity(dailyOmzet);

  const productPerformance: ProductPerformanceRow[] =
    productRaw.length > 0
      ? productRaw
          .map((p) => ({
            produk: String(p.produk ?? ''),
            total_transaksi: Number(
              p.total_transaksi ?? p.jumlah_transaksi ?? p.trx_count ?? 0
            ),
            total_unit: Number(p.total_unit ?? p.unit ?? 0),
            total_omzet: Number(p.total_omzet ?? p.omzet ?? 0),
          }))
          .sort((a, b) => b.total_omzet - a.total_omzet)
      : hasProductPerf
        ? []
        : aggregateByProduct(dailyOmzet);

  const regionalTxSum = regionalPerformance.reduce(
    (acc, r) => acc + (r.total_transaksi ?? 0),
    0
  );

  const totalOmzet = Number(
    raw.total_omzet ??
      summary.total_omzet ??
      firstExecKpi.total_omzet ??
      dailyOmzet.reduce((sum, r) => sum + r.omzet, 0)
  );
  const totalUnit = Number(
    raw.total_unit ??
      summary.total_unit ??
      firstExecKpi.total_unit ??
      dailyOmzet.reduce((sum, r) => sum + r.unit, 0)
  );
  const totalTransaksi = Number(
    raw.total_transaksi ??
      summary.total_transaksi ??
      firstExecKpi.total_transaksi ??
      (regionalTxSum > 0 ? regionalTxSum : summary.record_count ?? dailyOmzet.length)
  );

  const avgOrderValueRaw = Number(
    raw.avg_order_value ??
      summary.avg_order_value ??
      firstExecKpi.avg_order_value ??
      (totalTransaksi > 0 ? totalOmzet / totalTransaksi : 0)
  );

  const channelSummaryRaw = Array.isArray(raw.channel_summary)
    ? (raw.channel_summary as Record<string, unknown>[])
    : [];
  const channelSummary: ChannelSummaryRow[] = channelSummaryRaw.map((c) => ({
    kanal: String(c.kanal ?? 'unknown'),
    total_transaksi: Number(c.total_transaksi ?? 0),
    total_unit: Number(c.total_unit ?? 0),
    total_omzet: Number(c.total_omzet ?? 0),
    kontribusi_persen: Number(c.kontribusi_persen ?? 0),
  }));

  const channelTrendRaw = Array.isArray(raw.channel_trend)
    ? (raw.channel_trend as Record<string, unknown>[])
    : [];
  const channelTrend: ChannelTrendPoint[] = channelTrendRaw.map((pt) => ({
    period_start: String(pt.period_start ?? ''),
    label: String(pt.label ?? ''),
    toko: Number(pt.toko ?? 0),
    marketplace: Number(pt.marketplace ?? 0),
    web: Number(pt.web ?? 0),
    total: Number(pt.total ?? 0),
  }));

  const lowStockRaw = Array.isArray(raw.low_stock_alerts)
    ? (raw.low_stock_alerts as Record<string, unknown>[])
    : [];
  const lowStockAlerts: LowStockAlertItem[] = lowStockRaw.map((item) => ({
    id: String(item.id ?? ''),
    name: String(item.name ?? ''),
    seller_name: String(item.seller_name ?? ''),
    kota: String(item.kota ?? ''),
    category: String(item.category ?? ''),
    stock: Number(item.stock ?? 0),
    price: Number(item.price ?? 0),
  }));

  return {
    scope: String(raw.scope ?? ctx.scope),
    branch_id: String(raw.branch_id ?? ctx.branchId),
    total_omzet: Number.isFinite(totalOmzet) ? totalOmzet : 0,
    total_unit: Number.isFinite(totalUnit) ? totalUnit : 0,
    total_transaksi: Number.isFinite(totalTransaksi) ? totalTransaksi : 0,
    avg_order_value: Number.isFinite(avgOrderValueRaw) ? avgOrderValueRaw : 0,
    regional_performance: regionalPerformance,
    product_performance: productPerformance,
    daily_omzet: dailyOmzet,
    channel_summary: channelSummary,
    channel_trend: channelTrend,
    low_stock_alerts: lowStockAlerts,
    active_kanal: (raw.active_kanal as string | null | undefined) ?? null,
    last_updated_at:
      (raw.last_updated_at as string | null | undefined) ??
      (firstExecKpi.updated_at as string | null | undefined) ??
      null,
  };
}

export async function getPipelineHealth(
  ctx: ScopeContext
): Promise<PipelineHealth> {
  const headers = new Headers(buildScopeHeaders(ctx));
  const res = await fetch(buildApiUrl('/health/pipeline'), {
    method: 'GET',
    credentials: 'same-origin',
    headers,
  });

  const body = (await res.json().catch(() => ({}))) as Partial<PipelineHealth>;
  if (!res.ok && res.status !== 503) {
    throw new Error(body.detail || `Health check failed (${res.status})`);
  }

  const freshnessList = Array.isArray(body.freshness) ? body.freshness : [];
  const primaryTable =
    freshnessList.find((item) => item.tabel === 'gold_omzet_harian') ??
    freshnessList[0];

  return {
    status: body.status ?? (res.ok ? 'healthy' : 'degraded'),
    database: body.database,
    within_sla: body.within_sla ?? res.ok,
    max_age_hours: body.max_age_hours ?? primaryTable?.max_age_hours ?? 24,
    freshness: freshnessList,
    checked_at: body.checked_at ?? null,
    dq_status: body.dq_status ?? primaryTable?.dq_status,
    last_loaded_at: body.last_loaded_at ?? primaryTable?.last_loaded_at ?? null,
    age_hours: body.age_hours ?? primaryTable?.age_hours ?? null,
    detail: body.detail ?? null,
  };
}

// ---------------------------------------------------------------------------
// Authenticated Store Management (/api/v1/store/*)
// ---------------------------------------------------------------------------

export interface StoreSellerSummary {
  id: string;
  prefix?: string;
  name: string;
  tagline?: string;
  category?: string;
  kota: string;
  whatsapp_phone?: string;
  avatar_url?: string;
  rating?: number;
}

export interface StoreSummaryStats {
  total_products: number;
  active_products: number;
  low_stock_products: number;
  total_stock_units?: number;
  total_stock_value?: number;
  zero_stock_products?: number;
  total_categories?: number;
  total_orders: number;
  total_omzet: number;
  orders_paid?: number;
  orders_packed?: number;
  orders_shipped?: number;
  orders_delivered?: number;
  chat_threads: number;
  unread_chats: number;
}

export interface StoreSummaryResponse {
  scope: string;
  branch_id: string;
  seller: StoreSellerSummary;
  stats: StoreSummaryStats;
}

export interface StoreProductListParams {
  q?: string;
  category?: string;
  seller_id?: string;
  kota?: string;
  low_stock_only?: boolean;
  include_inactive?: boolean;
  limit?: number;
  offset?: number;
}

export interface StoreProductListResponse {
  items: ShopProduct[];
  total: number;
  limit: number;
  offset: number;
}

export interface StoreProductCreatePayload {
  seller_id?: string;
  sku?: string;
  category?: string;
  is_core?: boolean;
  name: string;
  description: string;
  price: number;
  original_price?: number | null;
  stock: number;
  image_url?: string;
  tags?: string[];
  specs?: Record<string, string | number | boolean>;
}

export interface StoreProductUpdatePayload {
  name?: string;
  description?: string;
  category?: string;
  is_core?: boolean;
  price?: number;
  original_price?: number | null;
  stock?: number;
  is_active?: boolean;
  image_url?: string;
  tags?: string[];
  specs?: Record<string, string | number | boolean>;
}

export type StoreOrderStatus = 'PAID' | 'PACKED' | 'SHIPPED' | 'DELIVERED';

export interface StoreOrderListParams {
  seller_id?: string;
  kota?: string;
  order_status?: string;
  limit?: number;
  offset?: number;
}

export interface StoreOrderListResponse {
  items: ShopOrder[];
  total: number;
  limit: number;
  offset: number;
}

export interface StoreOrderStatusUpdateResponse extends ShopOrder {
  status_waha_notified?: boolean;
  status_waha_detail?: string;
  waha_notification_sent?: boolean;
  logistics_dispatched?: boolean;
  logistics_detail?: string;
}

export interface StoreChatThread extends ShopChatThread {
  kota?: string;
}

function buildOptionalQuery(entries: Record<string, string | number | boolean | undefined>): string {
  const qs = new URLSearchParams();
  for (const [key, val] of Object.entries(entries)) {
    if (val === undefined || val === null) continue;
    const strVal = String(val).trim();
    if (!strVal || strVal === 'ALL') continue;
    qs.set(key, strVal);
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : '';
}

export async function fetchStoreSummary(
  ctx: ScopeContext,
  sellerId?: string
): Promise<StoreSummaryResponse> {
  const query = buildOptionalQuery({ seller_id: sellerId });
  return requestJson<StoreSummaryResponse>(`/api/v1/store/summary${query}`, ctx, {
    method: 'GET',
  });
}

export async function fetchStoreProducts(
  ctx: ScopeContext,
  params?: StoreProductListParams
): Promise<StoreProductListResponse> {
  const query = buildOptionalQuery({
    q: params?.q,
    category: params?.category,
    seller_id: params?.seller_id,
    kota: params?.kota,
    low_stock_only: params?.low_stock_only ? 'true' : undefined,
    include_inactive:
      params?.include_inactive === undefined ? undefined : String(params.include_inactive),
    limit: params?.limit,
    offset: params?.offset,
  });
  return requestJson<StoreProductListResponse>(`/api/v1/store/products${query}`, ctx, {
    method: 'GET',
  });
}

export async function createStoreProduct(
  ctx: ScopeContext,
  payload: StoreProductCreatePayload
): Promise<ShopProduct> {
  return requestJson<ShopProduct>('/api/v1/store/products', ctx, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updateStoreProduct(
  ctx: ScopeContext,
  productId: string,
  payload: StoreProductUpdatePayload
): Promise<ShopProduct> {
  return requestJson<ShopProduct>(
    `/api/v1/store/products/${encodeURIComponent(productId)}`,
    ctx,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export async function fetchStoreOrders(
  ctx: ScopeContext,
  params?: StoreOrderListParams
): Promise<StoreOrderListResponse> {
  const query = buildOptionalQuery({
    seller_id: params?.seller_id,
    kota: params?.kota,
    order_status: params?.order_status,
    limit: params?.limit,
    offset: params?.offset,
  });
  return requestJson<StoreOrderListResponse>(`/api/v1/store/orders${query}`, ctx, {
    method: 'GET',
  });
}

export async function updateStoreOrderStatus(
  ctx: ScopeContext,
  orderId: string,
  sellerId: string,
  orderStatus: StoreOrderStatus,
  courierCode?: 'JNE' | 'SICEPAT' | 'ANTERAJA'
): Promise<StoreOrderStatusUpdateResponse> {
  return requestJson<StoreOrderStatusUpdateResponse>(
    `/api/v1/store/orders/${encodeURIComponent(orderId)}/status`,
    ctx,
    {
      method: 'PATCH',
      body: JSON.stringify({
        seller_id: sellerId,
        order_status: orderStatus,
        ...(courierCode ? { courier_code: courierCode } : {}),
      }),
    }
  );
}

export async function fetchStoreChatThreads(
  ctx: ScopeContext,
  sellerId?: string,
  limit = 100
): Promise<StoreChatThread[]> {
  const query = buildOptionalQuery({ seller_id: sellerId, limit });
  const res = await requestJson<{ items?: StoreChatThread[] }>(
    `/api/v1/store/chat/threads${query}`,
    ctx,
    { method: 'GET' }
  );
  return Array.isArray(res.items) ? res.items : [];
}

export async function fetchStoreChatMessages(
  ctx: ScopeContext,
  threadId: string
): Promise<ShopChatMessage[]> {
  const res = await requestJson<{ items?: ShopChatMessage[] }>(
    `/api/v1/store/chat/threads/${encodeURIComponent(threadId)}/messages`,
    ctx,
    { method: 'GET' }
  );
  return Array.isArray(res.items) ? res.items : [];
}

export async function sendStoreChatMessage(
  ctx: ScopeContext,
  threadId: string,
  senderName: string,
  text: string,
  attachments: ChatAttachment[] = []
): Promise<ShopChatMessage> {
  return requestJson<ShopChatMessage>(
    `/api/v1/store/chat/threads/${encodeURIComponent(threadId)}/messages`,
    ctx,
    {
      method: 'POST',
      body: JSON.stringify({
        sender_name: senderName,
        text,
        ...(attachments.length > 0 ? { attachments } : {}),
      }),
    }
  );
}

// ---------------------------------------------------------------------------
// Authenticated AI Analytics Proxy (/api/v1/analytics/*)
// ---------------------------------------------------------------------------

export interface AnalyticsQueryStep {
  tool?: string;
  parameter?: Record<string, unknown>;
  sql?: string | null;
  [key: string]: unknown;
}

export interface AnalyticsChatResponse {
  status: string;
  jawaban: string;
  periode?: string | null;
  chart_url?: string | null;
  query_dipakai?: AnalyticsQueryStep[] | Record<string, unknown> | string | null;
  audio_mime?: string | null;
  audio_base64?: string | null;
  session_id?: string | null;
  session_title?: string | null;
}

export interface AnalyticsVoiceTranscribeResponse {
  text: string;
}

export interface AnalyticsVoiceResponse {
  pertanyaan_terbaca?: string | null;
  status: string;
  jawaban: string;
  periode?: string | null;
  chart_url?: string | null;
  query_dipakai?: AnalyticsQueryStep[] | Record<string, unknown> | string | null;
  audio_mime?: string | null;
  audio_base64?: string | null;
  session_id?: string | null;
  session_title?: string | null;
}

export interface AnalyticsSessionMessage {
  id: string;
  role: 'user' | 'assistant';
  mode: 'text' | 'voice';
  content: string;
  status?: string | null;
  periode?: string | null;
  chart_url?: string | null;
  query_dipakai?: unknown;
  created_at: string;
}

export interface AnalyticsSessionSummary {
  id: string;
  title: string;
  kanal: string;
  message_count: number;
  is_pinned?: boolean;
  last_message_preview: string;
  created_at: string;
  updated_at: string;
}

export interface AnalyticsSessionDetail {
  id: string;
  title: string;
  kanal: string;
  message_count: number;
  is_pinned?: boolean;
  messages: AnalyticsSessionMessage[];
  created_at: string;
  updated_at: string;
}

export interface AuditQueryItem {
  id: number;
  waktu: string;
  kanal: string;
  pertanyaan: string;
  status: string;
  jawaban?: string | null;
  query_dipakai?: unknown;
  chart_url?: string | null;
  user_role?: string | null;
  used_rag?: boolean;
}

function buildVoiceAudioFormData(audioBlobOrFile: Blob | File): FormData {
  const formData = new FormData();
  const mime = (audioBlobOrFile.type || '').toLowerCase();
  const extFromType = mime.includes('ogg')
    ? 'ogg'
    : mime.includes('wav')
      ? 'wav'
      : mime.includes('mpeg') || mime.includes('mp3')
        ? 'mp3'
        : mime.includes('mp4') || mime.includes('m4a')
          ? 'm4a'
          : mime.includes('flac')
            ? 'flac'
            : 'webm';
  const filename =
    audioBlobOrFile instanceof File && audioBlobOrFile.name
      ? audioBlobOrFile.name
      : `voice-note.${extFromType}`;
  formData.append('suara', audioBlobOrFile, filename);
  return formData;
}

export async function askAnalyticsChat(
  ctx: ScopeContext,
  pertanyaan: string,
  sessionId?: string,
  options?: { mode?: 'text' | 'voice'; includeAudio?: boolean }
): Promise<AnalyticsChatResponse> {
  const payload: Record<string, unknown> = {
    pertanyaan,
    session_id: sessionId || 'new',
  };
  if (options?.mode !== undefined) {
    payload.mode = options.mode;
  }
  if (options?.includeAudio !== undefined) {
    payload.include_audio = options.includeAudio;
  }
  return requestJson<AnalyticsChatResponse>('/api/v1/analytics/chat', ctx, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function transcribeAnalyticsVoice(
  ctx: ScopeContext,
  audioBlobOrFile: Blob | File
): Promise<AnalyticsVoiceTranscribeResponse> {
  const formData = buildVoiceAudioFormData(audioBlobOrFile);
  return requestJson<AnalyticsVoiceTranscribeResponse>(
    '/api/v1/analytics/voice/transcribe',
    ctx,
    {
      method: 'POST',
      body: formData,
    }
  );
}

export async function askAnalyticsVoice(
  ctx: ScopeContext,
  audioBlobOrFile: Blob | File,
  sessionId?: string
): Promise<AnalyticsVoiceResponse> {
  const formData = buildVoiceAudioFormData(audioBlobOrFile);
  formData.append('session_id', sessionId || 'new');

  return requestJson<AnalyticsVoiceResponse>('/api/v1/analytics/voice', ctx, {
    method: 'POST',
    body: formData,
  });
}

export async function fetchAnalyticsSessions(
  ctx: ScopeContext,
  limit = 30
): Promise<AnalyticsSessionSummary[]> {
  const res = await requestJson<{ items?: AnalyticsSessionSummary[] }>(
    `/api/v1/analytics/sessions?limit=${encodeURIComponent(String(limit))}`,
    ctx,
    { method: 'GET' }
  );
  return Array.isArray(res.items) ? res.items : [];
}

export async function createAnalyticsSession(
  ctx: ScopeContext,
  title?: string
): Promise<AnalyticsSessionDetail> {
  return requestJson<AnalyticsSessionDetail>('/api/v1/analytics/sessions', ctx, {
    method: 'POST',
    body: JSON.stringify(title ? { title } : {}),
  });
}

export async function fetchAnalyticsSessionDetail(
  ctx: ScopeContext,
  sessionId: string
): Promise<AnalyticsSessionDetail> {
  return requestJson<AnalyticsSessionDetail>(
    `/api/v1/analytics/sessions/${encodeURIComponent(sessionId)}`,
    ctx,
    { method: 'GET' }
  );
}

export async function deleteAnalyticsSession(
  ctx: ScopeContext,
  sessionId: string
): Promise<void> {
  await requestJson<{ ok: boolean }>(
    `/api/v1/analytics/sessions/${encodeURIComponent(sessionId)}`,
    ctx,
    { method: 'DELETE' }
  );
}

export async function pinAnalyticsSession(
  ctx: ScopeContext,
  sessionId: string,
  isPinned: boolean
): Promise<AnalyticsSessionDetail> {
  return requestJson<AnalyticsSessionDetail>(
    `/api/v1/analytics/sessions/${encodeURIComponent(sessionId)}`,
    ctx,
    {
      method: 'PATCH',
      body: JSON.stringify({ is_pinned: isPinned }),
    }
  );
}

export async function fetchAnalyticsAudit(
  ctx: ScopeContext,
  limit = 20
): Promise<AuditQueryItem[]> {
  const res = await requestJson<{ items?: AuditQueryItem[] }>(
    `/api/v1/analytics/audit?limit=${encodeURIComponent(String(limit))}`,
    ctx,
    { method: 'GET' }
  );
  return Array.isArray(res.items) ? res.items : [];
}

// ---------------------------------------------------------------------------
// Google OAuth2 Session & User Management (/api/v1/auth/*, /api/v1/users/*)
// ---------------------------------------------------------------------------

export async function fetchCurrentUser(): Promise<AuthMeResponse | null> {
  const headers = new Headers();
  if (OPTIONAL_API_KEY) {
    headers.set('X-API-Key', OPTIONAL_API_KEY);
  }
  const res = await fetch(buildApiUrl('/api/v1/auth/me'), {
    method: 'GET',
    credentials: 'same-origin',
    headers,
  });
  if (res.status === 401) {
    return null;
  }
  if (!res.ok) {
    const message = await parseErrorMessage(res);
    throw new Error(message);
  }
  return res.json() as Promise<AuthMeResponse>;
}

export async function logoutSession(): Promise<void> {
  const res = await fetch(buildApiUrl('/api/v1/auth/logout'), {
    method: 'POST',
    credentials: 'same-origin',
  });
  if (!res.ok) {
    const message = await parseErrorMessage(res);
    throw new Error(message);
  }
}

export async function fetchUsers(ctx: ScopeContext): Promise<ManagedUser[]> {
  const res = await requestJson<{ items?: ManagedUser[] }>('/api/v1/users', ctx, {
    method: 'GET',
  });
  return Array.isArray(res.items) ? res.items : [];
}

export async function createUser(
  ctx: ScopeContext,
  payload: CreateUserPayload
): Promise<ManagedUser> {
  return requestJson<ManagedUser>('/api/v1/users', ctx, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updateUser(
  ctx: ScopeContext,
  userId: number,
  payload: UpdateUserPayload
): Promise<ManagedUser> {
  return requestJson<ManagedUser>(
    `/api/v1/users/${encodeURIComponent(String(userId))}`,
    ctx,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export async function deleteUser(
  ctx: ScopeContext,
  userId: number
): Promise<void> {
  await requestJson<{ ok: boolean }>(
    `/api/v1/users/${encodeURIComponent(String(userId))}`,
    ctx,
    {
      method: 'DELETE',
    }
  );
}

// ---------------------------------------------------------------------------
// Operational Notifications (/api/v1/notifications/*)
// ---------------------------------------------------------------------------

export type NotificationCategory = 'stock' | 'approval' | 'chat' | 'error' | 'order';

export interface AppNotificationItem {
  id: number;
  event_type: string;
  category: NotificationCategory;
  severity: 'info' | 'warning' | 'error';
  title: string;
  message: string;
  branch_id: string;
  target_page: string;
  is_read: boolean;
  metadata?: Record<string, unknown>;
  created_at: string;
}

export interface NotificationListResponse {
  items: AppNotificationItem[];
  unread_count: number;
  total: number;
}

export async function fetchNotifications(
  ctx: ScopeContext,
  options?: { limit?: number; category?: string }
): Promise<NotificationListResponse> {
  const params = new URLSearchParams();
  if (options?.limit) params.set('limit', String(options.limit));
  if (options?.category && options.category !== 'all') {
    params.set('category', options.category);
  }
  const qs = params.toString();
  return requestJson<NotificationListResponse>(
    `/api/v1/notifications${qs ? `?${qs}` : ''}`,
    ctx,
    { method: 'GET' }
  );
}

export async function markNotificationRead(
  ctx: ScopeContext,
  notificationId: number
): Promise<void> {
  await requestJson<{ ok: boolean }>(
    `/api/v1/notifications/${encodeURIComponent(String(notificationId))}/read`,
    ctx,
    { method: 'POST' }
  );
}

export async function markAllNotificationsRead(
  ctx: ScopeContext
): Promise<{ ok: boolean; marked_count: number }> {
  return requestJson<{ ok: boolean; marked_count: number }>(
    '/api/v1/notifications/read-all',
    ctx,
    { method: 'POST' }
  );
}
