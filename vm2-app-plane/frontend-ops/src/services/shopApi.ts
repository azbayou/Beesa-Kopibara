export interface ShopSeller {
  id: string;
  prefix?: string;
  name: string;
  tagline: string;
  category: string;
  kota: string;
  whatsapp_phone: string;
  avatar_url: string;
  rating: number;
  product_count?: number;
  low_stock_count?: number;
  created_at?: string;
}

export interface ShopProduct {
  id: string;
  seller_id: string;
  seller_name: string;
  kota: string;
  category: string;
  is_core: boolean;
  name: string;
  description: string;
  price: number;
  original_price?: number | null;
  stock: number;
  image_url: string;
  tags: string[];
  specs: Record<string, string | number | boolean>;
  sold_count: number;
  rating: number;
  is_active: boolean;
  updated_at?: string;
}

export interface ProductListResult {
  items: ShopProduct[];
  total: number;
  limit: number;
  offset: number;
}

export interface CartItem {
  product: ShopProduct;
  qty: number;
}

export interface ShopOrderItem {
  product_id: string;
  seller_id: string;
  seller_name: string;
  kota: string;
  name: string;
  qty: number;
  unit_price: number;
  subtotal: number;
  trx_id: string;
  remaining_stock?: number;
}

export interface ShipmentEvent {
  id?: number;
  status: 'PICKUP' | 'IN_TRANSIT' | 'DELIVERED';
  location: string;
  note: string;
  occurred_at: string;
}

export interface OrderShipment {
  id: string;
  order_id: string;
  tracking_number: string;
  courier_code: string;
  courier_name: string;
  origin_city: string;
  destination_city: string;
  destination_address: string;
  current_status: 'PICKUP' | 'IN_TRANSIT' | 'DELIVERED';
  dispatched_at: string;
  delivered_at?: string | null;
  updated_at: string;
  events: ShipmentEvent[];
}

export interface ShopOrder {
  id: string;
  seller_id: string;
  kota: string;
  buyer_session_id: string;
  buyer_name: string;
  buyer_phone: string;
  buyer_city: string;
  buyer_address: string;
  payment_method: 'SALDO_KOPIBARA' | 'QRIS_KOPIBARA' | 'VA_KOPIBARA';
  payment_status: string;
  order_status: 'PAID' | 'PACKED' | 'SHIPPED' | 'DELIVERED';
  items: ShopOrderItem[];
  total_amount: number;
  waha_notified: boolean;
  waha_detail: string;
  dwh_synced: boolean;
  created_at: string;
  shipment?: OrderShipment | null;
}

export interface ShopChatThread {
  id: string;
  buyer_session_id: string;
  buyer_name: string;
  buyer_phone?: string;
  seller_id: string;
  seller_name: string;
  product_id?: string | null;
  product_name?: string | null;
  last_message: string;
  unread_for_seller: number;
  unread_for_buyer: number;
  updated_at: string;
}

export interface ChatAttachment {
  type: 'product' | 'image' | 'document';
  product_id?: string | null;
  seller_id?: string | null;
  seller_name?: string | null;
  name?: string | null;
  category?: string | null;
  price?: number | null;
  stock?: number | null;
  image_url?: string | null;
  url?: string | null;
  mime_type?: string | null;
  size_bytes?: number | null;
}

export interface ShopChatMessage {
  id: string;
  thread_id: string;
  sender_role: 'buyer' | 'seller';
  sender_name: string;
  text: string;
  attachments?: ChatAttachment[];
  created_at: string;
}

export interface AiAssistantResponse {
  answer: string;
  filters_used: Record<string, unknown>;
  products: ShopProduct[];
}

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '/api';
const NORMALIZED_BASE = RAW_BASE.replace(/\/$/, '');

function shopUrl(path: string): string {
  const suffix = path.startsWith('/') ? path : `/${path}`;
  if (NORMALIZED_BASE === '/api') {
    return `/api/v1/shop${suffix}`;
  }
  return `${NORMALIZED_BASE}/v1/shop${suffix}`;
}

async function shopJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await fetch(shopUrl(path), { ...init, headers });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err?.detail === 'string') msg = err.detail;
      else if (Array.isArray(err?.detail)) {
        msg = err.detail.map((e: { msg?: string }) => e.msg || 'Invalid').join('; ');
      }
    } catch {
      // ignore json parse failure
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export function formatRupiah(value: number): string {
  return 'Rp ' + Math.round(value || 0).toLocaleString('id-ID');
}

const memoryStorage: Record<string, string> = {};

function safeGetStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return memoryStorage[key] ?? null;
  }
}

function safeSetStorage(key: string, value: string): void {
  memoryStorage[key] = value;
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // in-memory fallback preserves session state when storage is blocked
  }
}

export function getBuyerSessionId(): string {
  const key = 'kopibara_buyer_session';
  const existing = safeGetStorage(key);
  if (existing) return existing;
  const created = `kopibara-${Math.random().toString(36).slice(2, 10)}`;
  safeSetStorage(key, created);
  return created;
}

export const DEFAULT_SALDO_KOPI_BARA = 2_500_000;
const SALDO_KOPI_BARA_KEY = 'kopibara_saldo_v1';

export function getSaldoKopiBara(): number {
  const raw = safeGetStorage(SALDO_KOPI_BARA_KEY);
  if (raw) {
    const parsed = Number(raw);
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : DEFAULT_SALDO_KOPI_BARA;
  }
  safeSetStorage(SALDO_KOPI_BARA_KEY, String(DEFAULT_SALDO_KOPI_BARA));
  return DEFAULT_SALDO_KOPI_BARA;
}

export function setSaldoKopiBara(amount: number): number {
  const safe = Math.max(0, Math.round(amount));
  safeSetStorage(SALDO_KOPI_BARA_KEY, String(safe));
  return safe;
}

export function productFallbackSvg(name: string, category: string): string {
  const shortTitle = (name || 'Kopibara').slice(0, 26).replace(/[<>&"]/g, '');
  const shortCat = (category || 'Kopi & Alat Seduh').slice(0, 20).replace(/[<>&"]/g, '');
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400" viewBox="0 0 400 400"><rect width="400" height="400" fill="#EFEBE0"/><rect x="20" y="20" width="360" height="360" fill="none" stroke="#D9D4C8" stroke-width="1"/><text x="200" y="192" font-family="Georgia, serif" font-size="22" font-weight="600" fill="#1E3A40" text-anchor="middle">${shortTitle}</text><text x="200" y="222" font-family="sans-serif" font-size="13" fill="#9E5B24" text-anchor="middle">${shortCat}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

export async function fetchSellers(): Promise<ShopSeller[]> {
  const data = await shopJson<{ items: ShopSeller[] }>('/sellers');
  return data.items || [];
}

export async function fetchProducts(params: {
  q?: string;
  category?: string;
  kota?: string;
  seller_id?: string;
  core_only?: boolean;
  in_stock_only?: boolean;
  sort?: string;
  limit?: number;
  offset?: number;
}): Promise<ProductListResult> {
  const qs = new URLSearchParams();
  if (params.q) qs.set('q', params.q);
  if (params.category && params.category !== 'ALL') qs.set('category', params.category);
  if (params.kota && params.kota !== 'ALL') qs.set('kota', params.kota);
  if (params.seller_id && params.seller_id !== 'ALL') qs.set('seller_id', params.seller_id);
  if (params.core_only) qs.set('core_only', 'true');
  if (params.in_stock_only) qs.set('in_stock_only', 'true');
  if (params.sort) qs.set('sort', params.sort);
  qs.set('limit', String(params.limit ?? 24));
  qs.set('offset', String(params.offset ?? 0));
  return shopJson<ProductListResult>(`/products?${qs.toString()}`);
}

export async function fetchProductDetail(productId: string): Promise<ShopProduct> {
  return shopJson<ShopProduct>(`/products/${encodeURIComponent(productId)}`);
}

export async function checkoutCart(payload: {
  buyer_session_id: string;
  buyer_name: string;
  buyer_phone: string;
  buyer_city: string;
  buyer_address: string;
  payment_method: 'SALDO_KOPIBARA' | 'QRIS_KOPIBARA' | 'VA_KOPIBARA';
  items: { product_id: string; qty: number }[];
}): Promise<ShopOrder> {
  return shopJson<ShopOrder>('/checkout', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function fetchBuyerOrders(
  buyerSessionId: string,
  limit = 30
): Promise<ShopOrder[]> {
  const qs = new URLSearchParams({
    buyer_session_id: buyerSessionId,
    limit: String(limit),
  });
  const res = await shopJson<{ items: ShopOrder[] }>(`/orders?${qs.toString()}`);
  return res.items || [];
}

export async function startChatThread(payload: {
  buyer_session_id: string;
  buyer_name: string;
  buyer_phone?: string;
  seller_id: string;
  product_id?: string;
  initial_message?: string;
}): Promise<ShopChatThread> {
  return shopJson<ShopChatThread>('/chat/threads', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function fetchBuyerChatThreads(
  buyerSessionId: string
): Promise<ShopChatThread[]> {
  const qs = new URLSearchParams({ buyer_session_id: buyerSessionId });
  const res = await shopJson<{ items: ShopChatThread[] }>(`/chat/threads?${qs.toString()}`);
  return res.items || [];
}

export async function fetchBuyerChatMessages(
  threadId: string,
  buyerSessionId: string
): Promise<ShopChatMessage[]> {
  const qs = new URLSearchParams({
    buyer_session_id: buyerSessionId,
    reader_role: 'buyer',
  });
  const res = await shopJson<{ items: ShopChatMessage[] }>(
    `/chat/threads/${encodeURIComponent(threadId)}/messages?${qs.toString()}`
  );
  return res.items || [];
}

export async function sendBuyerChatMessage(
  threadId: string,
  payload: { buyer_session_id: string; sender_name: string; text: string }
): Promise<ShopChatMessage> {
  return shopJson<ShopChatMessage>(`/chat/threads/${encodeURIComponent(threadId)}/messages`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function askAiAssistant(
  buyerSessionId: string,
  question: string,
  activeBranch?: string
): Promise<AiAssistantResponse> {
  return shopJson<AiAssistantResponse>('/ai-assistant', {
    method: 'POST',
    body: JSON.stringify({
      buyer_session_id: buyerSessionId,
      question,
      ...(activeBranch ? { active_branch: activeBranch } : {}),
    }),
  });
}

export function logShopEvent(payload: {
  event_type: 'view' | 'search' | 'add_to_cart' | 'checkout';
  buyer_session_id: string;
  product_id?: string;
  seller_id?: string;
  metadata?: Record<string, unknown>;
}): void {
  void shopJson('/events', {
    method: 'POST',
    body: JSON.stringify(payload),
  }).catch(() => {});
}
