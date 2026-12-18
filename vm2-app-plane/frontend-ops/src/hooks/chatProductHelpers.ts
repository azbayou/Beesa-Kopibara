export interface AttachmentBranchSource {
  seller_id?: string | null;
  seller_name?: string | null;
}

export interface SellerBranchRef {
  id: string;
  kota: string;
}

export interface RecommendedProductCheckSource {
  is_active?: boolean;
  stock: number;
}

export interface RecommendedProductValidation {
  ok: boolean;
  error: string;
}

const KNOWN_BRANCH_CITIES = ['Jakarta', 'Bandung', 'Surabaya', 'Medan', 'Makassar'] as const;

export function resolveAttachmentBranchCity(
  att: AttachmentBranchSource,
  sellers: readonly SellerBranchRef[],
  fallbackBranch: string
): string {
  if (att.seller_id) {
    const matched = sellers.find((s) => s.id === att.seller_id);
    if (matched?.kota) {
      return matched.kota;
    }
  }
  const nameLower = String(att.seller_name || '').toLowerCase();
  if (nameLower) {
    const cityMatch = KNOWN_BRANCH_CITIES.find((city) =>
      nameLower.includes(city.toLowerCase())
    );
    if (cityMatch) {
      return cityMatch;
    }
  }
  return fallbackBranch;
}

export function validateRecommendedProductForCart(
  product: RecommendedProductCheckSource | null | undefined
): RecommendedProductValidation {
  if (!product) {
    return {
      ok: false,
      error: 'Produk tidak tersedia di etalase saat ini.',
    };
  }
  if (product.is_active === false) {
    return {
      ok: false,
      error: 'Produk ini sedang tidak aktif di etalase.',
    };
  }
  if (product.stock <= 0) {
    return {
      ok: false,
      error: 'Maaf, stok produk ini sedang habis.',
    };
  }
  return { ok: true, error: '' };
}
