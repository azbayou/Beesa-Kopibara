-- Normalize legacy customer display names ("Pelanggan Kopi Bara", "Pelanggan Beeli")
-- to unified "Pelanggan Kopibara" across chat and storefront order records.

BEGIN;

UPDATE app.shop_chat_threads
SET buyer_name = 'Pelanggan Kopibara'
WHERE LOWER(BTRIM(buyer_name)) IN ('pelanggan kopi bara', 'pelanggan beeli');

UPDATE app.shop_chat_messages
SET sender_name = 'Pelanggan Kopibara'
WHERE sender_role = 'buyer'
  AND LOWER(BTRIM(sender_name)) IN ('pelanggan kopi bara', 'pelanggan beeli');

UPDATE app.shop_orders
SET buyer_name = 'Pelanggan Kopibara'
WHERE LOWER(BTRIM(buyer_name)) IN ('pelanggan kopi bara', 'pelanggan beeli');

COMMIT;
