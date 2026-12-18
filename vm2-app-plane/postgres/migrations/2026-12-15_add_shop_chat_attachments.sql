-- Add JSONB attachments column for rich product cards / media metadata in shop chat
-- and remove legacy empty ghost threads that have zero messages.

BEGIN;

ALTER TABLE app.shop_chat_messages
    ADD COLUMN IF NOT EXISTS attachments jsonb NOT NULL DEFAULT '[]'::jsonb;

DELETE FROM app.shop_chat_threads t
WHERE NOT EXISTS (
    SELECT 1 FROM app.shop_chat_messages m WHERE m.thread_id = t.id
);

COMMIT;
