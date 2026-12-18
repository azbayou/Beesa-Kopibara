-- ==============================================================================
-- Migration: 2026-12-14_add_logistics_schema.sql
-- Create isolated `logistics` schema (`logistics.shipments` &
-- `logistics.shipment_events`) for external 3PL shipment tracking (JNE /
-- SiCepat / AnterAja) without modifying `app.shop_orders`.
-- ==============================================================================
BEGIN;

CREATE SCHEMA IF NOT EXISTS logistics;
REVOKE ALL ON SCHEMA logistics FROM PUBLIC;
GRANT USAGE ON SCHEMA logistics TO role_fastapi;
REVOKE ALL ON SCHEMA logistics FROM role_airflow, role_readonly_mart;

CREATE TABLE IF NOT EXISTS logistics.shipments (
    id                  text PRIMARY KEY,
    order_id            text NOT NULL UNIQUE REFERENCES app.shop_orders(id) ON DELETE CASCADE,
    tracking_number     text NOT NULL UNIQUE,
    courier_code        text NOT NULL,
    courier_name        text NOT NULL,
    origin_city         text NOT NULL,
    destination_city    text NOT NULL,
    destination_address text NOT NULL DEFAULT '',
    current_status      text NOT NULL CHECK (current_status IN ('PICKUP', 'IN_TRANSIT', 'DELIVERED')),
    dispatched_at       timestamptz NOT NULL DEFAULT now(),
    delivered_at        timestamptz,
    updated_at          timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE logistics.shipments IS
    'Data pengiriman eksternal (3PL) terpisah dari tabel order merchant.';

CREATE INDEX IF NOT EXISTS idx_logistics_shipments_order_id
    ON logistics.shipments (order_id);
CREATE INDEX IF NOT EXISTS idx_logistics_shipments_status_updated
    ON logistics.shipments (current_status, updated_at DESC);

CREATE TABLE IF NOT EXISTS logistics.shipment_events (
    id          bigserial PRIMARY KEY,
    shipment_id text NOT NULL REFERENCES logistics.shipments(id) ON DELETE CASCADE,
    status      text NOT NULL CHECK (status IN ('PICKUP', 'IN_TRANSIT', 'DELIVERED')),
    location    text NOT NULL DEFAULT '',
    note        text NOT NULL DEFAULT '',
    occurred_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (shipment_id, status)
);

COMMENT ON TABLE logistics.shipment_events IS
    'Riwayat checkpoint pergerakan paket (PICKUP -> IN_TRANSIT -> DELIVERED) dari jasa kirim eksternal.';

CREATE INDEX IF NOT EXISTS idx_logistics_events_shipment_time
    ON logistics.shipment_events (shipment_id, occurred_at ASC, id ASC);

REVOKE ALL ON TABLE logistics.shipments, logistics.shipment_events
    FROM PUBLIC, role_airflow, role_readonly_mart;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE logistics.shipments, logistics.shipment_events
    TO role_fastapi;
GRANT USAGE, SELECT ON SEQUENCE logistics.shipment_events_id_seq
    TO role_fastapi;

COMMIT;
