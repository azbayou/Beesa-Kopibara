-- =============================================================================
-- Migration: Rebrand Beeli Coffee & Pantry -> Kopibara (2026-12-13)
-- Idempotent DML updates on live app.shop_sellers, app.shop_products,
-- and app.shop_chat_threads. Preserves existing seller_id slugs, product PKs
-- (incl. -COK, -SRP), stock levels, sold counts, orders, and 2,412 CSV rows.
-- =============================================================================

BEGIN;

-- 1. Rebrand the 5 official branch sellers (keeping internal IDs stable)
UPDATE app.shop_sellers
SET
    name = CASE id
        WHEN 'beeli-jakarta' THEN 'Kopibara Jakarta'
        WHEN 'beeli-bandung' THEN 'Kopibara Bandung'
        WHEN 'beeli-surabaya' THEN 'Kopibara Surabaya'
        WHEN 'beeli-medan' THEN 'Kopibara Medan'
        WHEN 'beeli-makassar' THEN 'Kopibara Makassar'
        ELSE name
    END,
    tagline = CASE id
        WHEN 'beeli-jakarta' THEN 'Roastery utama Jakarta — biji spesialti, bahan kedai & alat seduh harian'
        WHEN 'beeli-bandung' THEN 'Roastery santai Bandung — stok fresh roast untuk seduhan rumahan & kedai kopi'
        WHEN 'beeli-surabaya' THEN 'Hub kopi Jawa Timur — pengiriman cepat kopi siap minum, susu oat & V60'
        WHEN 'beeli-medan' THEN 'Cabang Sumatera Utara — pilihan biji Gayo, cokelat & sirup barista'
        WHEN 'beeli-makassar' THEN 'Cabang Indonesia Timur — gula aren cair organik, teh melati & alat seduh'
        ELSE tagline
    END,
    category = 'Kopi & Alat Seduh',
    avatar_url = '/kopibara/logo.webp'
WHERE id IN (
    'beeli-jakarta',
    'beeli-bandung',
    'beeli-surabaya',
    'beeli-medan',
    'beeli-makassar'
);

-- 2. Sync denormalized seller_name on products & active chat threads
UPDATE app.shop_products AS p
SET seller_name = s.name
FROM app.shop_sellers AS s
WHERE p.seller_id = s.id
  AND p.seller_name IS DISTINCT FROM s.name;

UPDATE app.shop_chat_threads AS t
SET seller_name = s.name
FROM app.shop_sellers AS s
WHERE t.seller_id = s.id
  AND t.seller_name IS DISTINCT FROM s.name;

-- 3. Update studio WebP photography across all 12 SKU suffixes (preserving stock & sold_count)
UPDATE app.shop_products
SET image_url = CASE
    WHEN id LIKE '%-ARB' THEN '/kopibara/products/kopi-arabika.webp'
    WHEN id LIKE '%-ROB' THEN '/kopibara/products/kopi-robusta.webp'
    WHEN id LIKE '%-TEH' THEN '/kopibara/products/teh-melati.webp'
    WHEN id LIKE '%-COK' THEN '/kopibara/products/cokelat-bubuk.webp'
    WHEN id LIKE '%-ARN' THEN '/kopibara/products/gula-aren-cair.webp'
    WHEN id LIKE '%-OAT' THEN '/kopibara/products/susu-oat.webp'
    WHEN id LIKE '%-SRP' THEN '/kopibara/products/sirup-vanila.webp'
    WHEN id LIKE '%-CLD' THEN '/kopibara/products/cold-brew.webp'
    WHEN id LIKE '%-V60' THEN '/kopibara/products/v60-dripper.webp'
    WHEN id LIKE '%-FRP' THEN '/kopibara/products/french-press.webp'
    WHEN id LIKE '%-FLT' THEN '/kopibara/products/filter-v60.webp'
    WHEN id LIKE '%-TMB' THEN '/kopibara/products/tumbler-kopibara.webp'
    ELSE image_url
END
WHERE id LIKE '%-ARB'
   OR id LIKE '%-ROB'
   OR id LIKE '%-TEH'
   OR id LIKE '%-COK'
   OR id LIKE '%-ARN'
   OR id LIKE '%-OAT'
   OR id LIKE '%-SRP'
   OR id LIKE '%-CLD'
   OR id LIKE '%-V60'
   OR id LIKE '%-FRP'
   OR id LIKE '%-FLT'
   OR id LIKE '%-TMB';

-- 4. Update accessory category to 'Alat Seduh' and rebrand Kopibara merchandise/specs
UPDATE app.shop_products
SET category = 'Alat Seduh'
WHERE is_core = FALSE
  AND category = 'Pelengkap Seduh';

UPDATE app.shop_products
SET
    name = 'Tumbler Kopibara Insulated 500ml',
    description = 'Tumbler vakum lapis ganda edisi maskot Kapibara bertopper imut, menjaga kopi tetap panas atau dingin seharian.',
    specs = jsonb_set(
        COALESCE(specs, '{}'::jsonb),
        '{warna}',
        '"Sage Kapibara"'::jsonb,
        true
    )
WHERE id LIKE '%-TMB';

UPDATE app.shop_products
SET specs = jsonb_set(
    COALESCE(specs, '{}'::jsonb),
    '{garansi}',
    '"1 Tahun Kopibara Care"'::jsonb,
    true
)
WHERE id LIKE '%-FRP';

COMMIT;
