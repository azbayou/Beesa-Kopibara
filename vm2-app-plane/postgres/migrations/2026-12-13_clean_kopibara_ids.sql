-- ==============================================================================
-- Migration: 2026-12-13_clean_kopibara_ids.sql
-- Purpose  : FK-safe, idempotent migration of legacy `beeli-*` seller IDs and
--            `*_HALU` payment methods to canonical `kopibara-*` & `*_KOPIBARA`.
-- Safe for repeated runs on both legacy DBs and already-migrated DBs.
-- ==============================================================================

BEGIN;

-- 1. Insert canonical `kopibara-*` seller rows before updating child FKs
INSERT INTO app.shop_sellers (
    id, prefix, name, tagline, category, kota, whatsapp_phone, avatar_url, rating, created_at
)
SELECT
    REPLACE(id, 'beeli-', 'kopibara-'),
    prefix,
    name,
    tagline,
    category,
    kota,
    whatsapp_phone,
    avatar_url,
    rating,
    created_at
FROM app.shop_sellers
WHERE id LIKE 'beeli-%'
ON CONFLICT (id) DO NOTHING;

-- 2. Re-point product catalog rows to `kopibara-*`
UPDATE app.shop_products
SET seller_id = REPLACE(seller_id, 'beeli-', 'kopibara-')
WHERE seller_id LIKE 'beeli-%';

-- 3. Re-point orders and normalize legacy payment_method values
UPDATE app.shop_orders
SET
    seller_id = CASE
        WHEN seller_id LIKE 'beeli-%' THEN REPLACE(seller_id, 'beeli-', 'kopibara-')
        ELSE seller_id
    END,
    payment_method = CASE payment_method
        WHEN 'SALDO_HALU' THEN 'SALDO_KOPIBARA'
        WHEN 'QRIS_HALU' THEN 'QRIS_KOPIBARA'
        WHEN 'VA_HALU' THEN 'VA_KOPIBARA'
        ELSE payment_method
    END
WHERE seller_id LIKE 'beeli-%'
   OR payment_method IN ('SALDO_HALU', 'QRIS_HALU', 'VA_HALU');

-- 4. Safely migrate chat threads without violating UNIQUE (buyer_session_id, seller_id)
UPDATE app.shop_chat_messages AS m
SET thread_id = target.id
FROM app.shop_chat_threads AS old_t
JOIN app.shop_chat_threads AS target
  ON target.buyer_session_id = old_t.buyer_session_id
 AND target.seller_id = REPLACE(old_t.seller_id, 'beeli-', 'kopibara-')
WHERE old_t.seller_id LIKE 'beeli-%'
  AND m.thread_id = old_t.id;

UPDATE app.shop_chat_threads AS target
SET
    unread_for_seller = target.unread_for_seller + old_t.unread_for_seller,
    unread_for_buyer = target.unread_for_buyer + old_t.unread_for_buyer,
    last_message = CASE
        WHEN old_t.updated_at > target.updated_at AND old_t.last_message <> '' THEN old_t.last_message
        ELSE target.last_message
    END,
    updated_at = GREATEST(target.updated_at, old_t.updated_at)
FROM app.shop_chat_threads AS old_t
WHERE old_t.seller_id LIKE 'beeli-%'
  AND target.buyer_session_id = old_t.buyer_session_id
  AND target.seller_id = REPLACE(old_t.seller_id, 'beeli-', 'kopibara-');

DELETE FROM app.shop_chat_threads AS old_t
USING app.shop_chat_threads AS target
WHERE old_t.seller_id LIKE 'beeli-%'
  AND target.buyer_session_id = old_t.buyer_session_id
  AND target.seller_id = REPLACE(old_t.seller_id, 'beeli-', 'kopibara-');

UPDATE app.shop_chat_threads
SET seller_id = REPLACE(seller_id, 'beeli-', 'kopibara-')
WHERE seller_id LIKE 'beeli-%';

-- 5. Update clickstream events
UPDATE app.shop_events
SET seller_id = REPLACE(seller_id, 'beeli-', 'kopibara-')
WHERE seller_id LIKE 'beeli-%';

-- 6. Remove obsolete `beeli-*` parent seller rows
DELETE FROM app.shop_sellers
WHERE id LIKE 'beeli-%';

COMMIT;
