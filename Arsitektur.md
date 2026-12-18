# Blueprint Arsitektur: Beesa Omnichannel Platform & Kopibara Storefront

> **Single Source of Truth:** Dokumen ini adalah spesifikasi teknis resmi untuk arsitektur terpisah (*Decoupled Medallion & Independent Serving Plane*) lintas-VM, kontrak data, keamanan jaringan, pipeline ELT DuckDB, otomasi n8n, WAHA customer-facing, dan runbook operasional pada **2 VM (masing-masing 4 GB RAM + 4 GB Swap)** dengan **1 Monorepo & 1 Stack Infra, 2 Identitas Brand Terpisah (`Beesa` & `Kopibara`)**.

---

## 1. Gambaran Umum & Topologi Multi-Cloud

Sistem memisahkan secara fisik **Data & Monitoring Plane (VM 1 — Azure)** dari **App & Serving Plane (VM 2 — AWS EC2)** agar aplikasi operasional, chatbot AI, gateway WhatsApp pelanggan, dan tabel Gold serving di VM 2 tetap berjalan mandiri (`<1ms` di bridge `app_net`) tanpa menyimpan atau membaca schema `raw` maupun `stg`:

| Plane | Cloud Provider & Region | Spesifikasi Minimum | Komponen Utama |
| :--- | :--- | :--- | :--- |
| **VM 1 — Data & Monitoring Plane** (`vm1-data-plane/`) | **Azure VM** (`indonesiacentral` / Indonesia Central) | 4 GB RAM + **4 GB Swap**, Ubuntu LTS, TZ `Asia/Jakarta` (WIB) | **Apache Airflow 2.9.3** (`LocalExecutor`, tanpa Redis/worker) + **DuckDB 1.1.3 Embedded** (Medallion `raw -> stg -> 7 DQ Rules -> Mart`) + **PostgreSQL 15** (`airflow_meta` saja, internal-only) + **Uptime Kuma** (`:3001`) |
| **VM 2 — App & Serving Plane** (`vm2-app-plane/`) | **AWS EC2** (`ap-southeast-3` / Jakarta, opt-in) + **Static Elastic IP** | 4 GB RAM + **4 GB Swap**, Ubuntu LTS, TZ `Asia/Jakarta` (WIB) | **Caddy 2.11.9** (pintu tunggal `80/443`, dual-domain Auto-SSL + Basic Auth + **Beesa Control Center & Etalase Kopibara** + proxy UI VM 1) + **FastAPI** + **n8n (SQLite)** (**13 Workflows**) + **WAHA (`NOWEB`)** + **PostgreSQL 15 Serving & Storefront `JSONB` (`produck`)** |

### Jaringan, DNS & Keamanan Lintas-Cloud
* **Private Mesh (Tailscale `100.x.y.z`, interface `tailscale0`):**
  * **VM 1 (Azure):** Port publik web/DB **nol**. Airflow Web UI (`8080`) dan Uptime Kuma (`3001`) di-bind ketat ke `${TAILSCALE_IP}`; Postgres VM 1 (`airflow_meta`) hanya hidup di bridge internal `data-plane-net` (tanpa host port `5432`).
  * **VM 2 (AWS EC2):** Postgres Serving (`produck`, port `5432`) di-bind ketat ke `${VM2_TAILSCALE_IP}:5432` (tidak pernah `0.0.0.0`) agar hanya VM 1 Airflow dan koneksi admin Tailscale yang dapat menulis `mart.*` dan menarik antrean `APPROVED`. WAHA (`3000`) di-bind ketat ke `127.0.0.1:3000` di produksi (diakses lewat SSH tunnel untuk QR) dan `127.0.0.1:3002` di lokal (`docker-compose.local.yml`).
  * Kedua VM dilengkapi systemd drop-in `/etc/systemd/system/docker.service.d/tailscale.conf` (`After=tailscaled.service`, `Wants=tailscaled.service`), `net.ipv4.ip_forward=1`, dan rule `ufw route allow in on br-+ / docker0 out on tailscale0`.
  * Kunci SSH privat (`.pem` / `.key`) dikecualikan di `.gitignore` dan seluruh `.dockerignore` agar tidak pernah masuk repositori maupun image Docker.
* **Public Ingress & Dual-Domain (DuckDNS + Caddy Auto-SSL `80/443` di VM 2):**
  * Dua domain DuckDNS — **`beesa.duckdns.org`** (platform Beesa) dan **`kopibaraa.duckdns.org`** (toko Kopibara) — diarahkan ke **AWS Elastic IP** milik VM 2:
    * `kopibaraa.duckdns.org` & `shop.kopibaraa.duckdns.org` (`:8089` lokal): **Publik tanpa Basic Auth** — **Kopibara — Roastery & Alat Seduh** (*Pure Buyer Storefront*: tema Pine `#1E3A40` / Caramel `#9E5B24`, Katalog 5 cabang × 12 produk dengan aset WebP `/kopibara/`, `Pesanan Saya`, `Chat Cabang`, Keranjang *single-branch* & Checkout ACID, Saldo simulasi `Rp 2.500.000`, `Tanya Kafi`, hanya mem-proxy `/api/v1/shop/*` ke FastAPI/PostgreSQL `JSONB`; tanpa *Seller View* maupun mutasi `/api/v1/store/*`).
    * `beesa.duckdns.org`: Redirect permanen **`308`** ke `https://app.beesa.duckdns.org{uri}`.
    * `app.beesa.duckdns.org` (`:8088` lokal): Dilindungi **Caddy Basic Auth** (`OPS_BASIC_AUTH_USER` / `OPS_BASIC_AUTH_HASH`), menyajikan **Beesa — Omnichannel Control Center** (tema Deep Slate `#0F172A`/`#1E293B` + Honey Amber `#D97706`, aset SVG `/beesa/`, badge `Merchant: Kopibara`, 6 modul sidebar: `Ringkasan Bisnis`, `Tanya Data & Suara`, `Pesanan & Stok`, `Pesan Pelanggan`, `Input Penjualan`, `Persetujuan Data`) dari `/srv/frontend` (tanpa container Nginx). Request `/api/*` dan `/health/pipeline` diproksi *same-origin* ke `fastapi:8000` dengan injeksi `X-API-Key` (**0 API key & 0 `N8N_WEBHOOK_SECRET` di bundle JS**).
    * `api.beesa.duckdns.org`: Dilindungi **Caddy Basic Auth**, kecuali `GET /health/pipeline` yang dibiarkan publik tanpa auth untuk monitoring eksternal.
    * `n8n.beesa.duckdns.org`: Reverse proxy ke `n8n:5678` (`flush_interval -1` untuk SSE/MCP Streamable HTTP) + Telegram Webhook. Seluruh webhook & MCP dilindungi `X-Webhook-Secret` (`GANTI-ID-WEBHOOK-SECRET`).
    * `status.beesa.duckdns.org`: Reverse proxy HTTPS melalui Tailscale ke Uptime Kuma di VM 1 (`{$VM1_TAILSCALE_IP}:3001`).
    * `airflow.beesa.duckdns.org`: Dilindungi **Caddy Basic Auth**, lalu reverse proxy HTTPS melalui Tailscale ke Airflow UI di VM 1 (`{$VM1_TAILSCALE_IP}:8080`) dengan `header_up -Authorization` agar Basic Auth Caddy tidak membentrokkan session/API Auth Airflow.
* **Airflow → n8n (VM 1 → VM 2):** DAG ELT Airflow memanggil webhook HTTPS n8n (`POST /webhook/pipeline-alert`) ketika DQ Gate gagal dengan menyertakan header `X-Webhook-Secret`.
* **Out-of-Band Monitoring Alerting:** Uptime Kuma di VM 1 mengirim alert Telegram langsung (*out-of-band*, tidak lewat n8n VM 2) ke grup Ops sehingga gangguan total pada VM 2 tetap terdeteksi.

### Diagram Arsitektur

```mermaid
flowchart LR
    subgraph EXT["External Users & Cloud APIs"]
        U0["Pembeli Publik\n(kopibaraa. / shop. Pure Buyer)"]
        U1["User Operasional Beesa\n(app.beesa. Control Center)"]
        GD["Google Drive\n(5-Folder RBAC Knowledge)"]
        TG["Telegram Bot\n(4 Divisi + Executive, Voice & Out-of-Band Alert)"]
        WA["WhatsApp Pelanggan\n(Kopibara Order & Status)"]
        OAI["OpenAI API\n(gpt-6-luna, gpt-transcribe,\ngpt-4o-mini-tts)"]
    end

    subgraph VM2["VM 2: AWS EC2 ap-southeast-3 — App & Serving Plane (4 GB RAM, Steady 2688m, EIP -> beesa. & kopibaraa.)"]
        CADDY["Caddy 2.11.9 + Static React (/srv/frontend)\n(Satu-satunya pintu 80/443, Dual-Domain Auto-SSL,\nkopibaraa. publik /api/v1/shop/*, app.beesa. Basic Auth + X-API-Key)"]
        API["FastAPI (:8000 internal)\n(Storefront ACID, /store/* RBAC, /analytics/* Proxy,\nIngest, Approval, Dashboard, /health/pipeline)"]
        N8N["n8n (:5678, SQLite)\n(13 Workflows: MCP Server, AI Agent & RAG,\nChatbot Kafi, Mock 3PL, Telegram, WAHA, Global Error Handler)"]
        WAHA["WAHA (:3000 internal, NOWEB, 512m)\n(Bind 127.0.0.1:3000 prod / 3002 lokal\nCustomer-Facing Only)"]
        PG2[("PostgreSQL 15: produck\n(Bind Tailscale :5432)\nSchema mart, app, rag, logistics & chat_memory")]
    end

    subgraph VM1["VM 1: Azure VM indonesiacentral — Data & Monitoring Plane (4 GB RAM, 0 Port Publik Web/DB)"]
        AF["Apache Airflow 2.9.3 LocalExecutor\n(:8080 Tailscale-Only)\n+ Embedded DuckDB 1.1.3 (raw & stg)"]
        PG1[("PostgreSQL 15\n(Internal Only)\nHANYA airflow_meta")]
        KUMA["Uptime Kuma (:3001 Tailscale-Only)\nMonitor Publik + Tailscale + Internal"]
    end

    U0 -->|HTTPS Publik /api/v1/shop/*| CADDY
    U1 -->|HTTPS + Basic Auth| CADDY
    TG -->|Webhook HTTPS| CADDY
    CADDY -->|/api/* + X-API-Key & /health/pipeline| API
    CADDY -->|flush_interval -1| N8N
    CADDY -->|Tailscale :3001 status.| KUMA
    CADDY -->|Tailscale :8080 -Authorization airflow.| AF

    API -->|Local app_net <1ms: RW app.*/logistics.*, RO mart.*| PG2
    API -->|X-Webhook-Secret: tanya-data/suara, kafi, 3PL, waha, beesa-notify| N8N
    API -.->|Best-effort REST API :8080 via Tailscale| AF
    N8N -->|Local app_net <1ms: RO mart/freshness/products, RW audit/rag/memory| PG2
    N8N -->|Schedule 7 hari / webhook sync| GD
    N8N -->|http://waha:3000/api/sendText| WAHA
    WAHA -->|WhatsApp Customer Only| WA
    N8N -->|LLM / Embedding / STT / TTS| OAI

    AF -->|Internal Metadata| PG1
    AF -->|Tailscale :5432: Tarik APPROVED & Publish Atomik mart+freshness| PG2
    AF -->|HTTPS + X-Webhook-Secret: pipeline-alert| CADDY

    N8N -->|AI Replies, 4-Divisi, DQ Alert & Error Handler| TG
    KUMA -->|Poll https://api./health/pipeline, app., n8n., kopibaraa.| CADDY
    KUMA -->|TCP :5432 via Tailscale| PG2
    KUMA -->|Alert Out-of-Band langsung ke Ops| TG
```

---

## 2. Alokasi Resource & Tuning (Strict 4 GB RAM per VM)

Setiap VM wajib mengaktifkan **4 GB Swap File** (`/swapfile`, `vm.swappiness=10`), timezone **WIB (`Asia/Jakarta`)**, Docker log rotation (`json-file`, `max-size: 10m`, `max-file: 3`), healthcheck, dan `mem_limit` ketat di `docker-compose.yml`.

### VM 1 — Azure Data & Monitoring Plane (`indonesiacentral`, Total Steady Limit: `2688m`)
| Service | Image / Stack | Memory Limit | Konfigurasi Kunci |
| :--- | :--- | :--- | :--- |
| **`postgres`** (`vm1-postgres`) | `postgres:15.20-alpine` (pinned) | `384m` | Khusus database `airflow_meta` (`shared_buffers=64MB`, `work_mem=4MB`, `max_connections=30`, role `role_airflow`). **Hanya di bridge internal `data-plane-net`** (tanpa host port `5432`). |
| **`airflow-init`** | `vm1-airflow:2.9.3` (transient boot) | `1024m` | `airflow db migrate`, set `airflow pools set duckdb_write_pool 1`, dan idempotent Admin user creation. |
| **`airflow-webserver`** | `vm1-airflow:2.9.3` (`2.9.3-python3.11` + `duckdb==1.1.3`) | `1024m` | `LocalExecutor`, `DAGS_ARE_PAUSED_AT_CREATION=True`, `ENABLE_PROXY_FIX=True`, `BASE_URL=https://airflow.${DOMAIN}`, `--workers 2`. Bind ketat `${TAILSCALE_IP}:8080`. |
| **`airflow-scheduler`** | `vm1-airflow:2.9.3` | `1024m` | `PARSING_PROCESSES=1`, healthcheck HTTP `:8974/health`, DuckDB `SET memory_limit='256MB'; SET threads=2;`. Tanpa `triggerer`, tanpa Celery/Redis. |
| **`uptime-kuma`** (`vm1-uptime-kuma`) | `louislam/uptime-kuma:1.23.17` (pinned) | `256m` | Bind ketat `${TAILSCALE_IP}:3001`; diproksi ke publik lewat `status.<DOMAIN>` dan mengirim alert Telegram langsung ke grup Ops. |

### VM 2 — AWS App & Serving Plane (`ap-southeast-3` opt-in, Total Steady Limit: `2688m` / `2.688 MiB`)
| Service | Image / Stack | Memory Limit | Konfigurasi Kunci |
| :--- | :--- | :--- | :--- |
| **`postgres-data`** (`vm2-postgres-data`) | `postgres:15.20-alpine` (pinned) | `512m` | Serving & OLTP Storefront DB **`produck`** (hanya schema `mart` & `app`, termasuk 7 tabel `app.shop_*` `JSONB` + GIN index). `shared_buffers=128MB`, `max_connections=40`, SCRAM-SHA-256. Bind ketat `${VM2_TAILSCALE_IP}:5432`. |
| **`caddy`** (`vm2-caddy`) | Multi-stage `node:20-alpine` → `caddy:2.11.9-alpine` | `128m` | Build static React Beesa Control Center & Etalase Kopibara (`NODE_OPTIONS=--max-old-space-size=1024`), Dual-Domain Auto-SSL, Basic Auth (`app.`/`api.`/`airflow.`), redirect `308` root `beesa.` → `app.`, publik `kopibaraa.` & `shop.kopibaraa.` (hanya proxy `/api/v1/shop/*`), proxy `status.` & `airflow.`. |
| **`fastapi`** (`vm2-fastapi`) | `python:3.11-slim` (non-root user) | `512m` | Uvicorn `--workers 2 --proxy-headers`, SQLAlchemy async + `asyncpg` (`produck`, transaksi ACID tunggal), 4-role RBAC, `/api/v1/store/*`, proxy aman `/api/v1/analytics/*` ke n8n (`N8N_BASE_URL`), checkout + bridge `app.sales_submissions` + trigger WAHA customer-only & `N8N_DIVISION_NOTIFY_WEBHOOK_URL` (`beesa-notify`). |
| **`n8n`** (`vm2-n8n`) | `n8nio/n8n:2.50.10` (pinned v2.x) | `1024m` | `EXECUTIONS_MODE=regular` (SQLite lokal), **13 workflows** termasuk `wf_n8n_error_handler.json` (Global `errorWorkflow`), `wf_telegram_division_notify.json` (`beesa-notify`), `wf_rag_ingest_gdrive.json` (`Schedule 7 hari`), `wf_rag_search.json`, `wf_kafi_chatbot.json`, `wf_mock_logistic.json`, `wf_shop_waha_notify.json` (`http://waha:3000`), & webhook `tanya-data`/`tanya-suara`, koneksi RO/RW ke `postgres-data:5432/produck`. |
| **`waha`** (`vm2-waha`) | `devlikeapro/waha:latest` (`NOWEB`) | `512m` | Volume `waha_sessions:/app/.sessions`, internal `http://waha:3000`, bind `127.0.0.1:${WAHA_HOST_PORT:-3000}:3000` (lokal `!override 127.0.0.1:3002:3000` agar tidak bentrok dengan `wasisten-waha`), `WAHA_DASHBOARD_ENABLED=true`, `WHATSAPP_SWAGGER_ENABLED=false`, healthcheck `/ping`. **Khusus customer-facing.** |

---

## 3. Desain Data & Integrasi (Data Contracts)

### A. Pemisahan Fisik Medallion (DuckDB di VM 1 vs `produck` di VM 2)
1. **VM 1 Embedded DuckDB (`/opt/airflow/data/medallion.duckdb`, volume `medallion_data`):**
   * **Schema `raw` (Bronze & Observability):**
     * `raw.sales_transactions`: Cermin snapshot baris `approval_status = 'APPROVED'` yang ditarik dari VM 2 (`source_submission_id BIGINT`, `batch_id`, `baris`, `trx_id`, `tanggal`, `kota`, `produk`, `qty`, `harga_satuan`, `kanal`, `source_system`, `approval_status`, `approved_by`, `ingested_at`).
     * `raw.ref_kota`: Sinkron dari VM 2 `app.ref_kota` (9 alias).
     * `raw.karantina_penjualan`: Baris gagal 7 aturan DQ beserta `alasan`, `payload` JSON, `created_at` (retensi 30 hari di `stg_sales.sql`).
     * `raw.dq_hasil`: Log evaluasi 7 aturan DQ per `batch_id`.
   * **Schema `stg` (Silver):** `stg.sales_transactions` (`trx_id` PK, bertipe `DATE`, `INTEGER`, `DECIMAL(18,2)`, disinkronkan hanya dari transaksi `APPROVED` yang lolos seluruh 7 aturan DQ; baris yang kemudian di-`REJECT` ikut dibersihkan).
   * **Schema `mart` (Staging Snapshot Lokal):** `mart.executive_kpi`, `mart.regional_sales`, `mart.product_sales`, `mart.gold_omzet_harian`.
2. **VM 2 Serving Postgres (Database: `produck` — HANYA Schema `mart` & `app`):**
   * **Secara fisik tidak memiliki schema `raw` maupun `stg`.**
   * **Schema `mart` (Gold Serving):** `mart.gold_omzet_harian`, `mart.executive_kpi`, `mart.regional_sales`, `mart.product_sales` (di-publish atomik dalam 1 transaksi Postgres oleh Airflow VM 1).
   * **Schema `app` (Aplikasi OLTP, Anti-Duplikat `REJECTED`, SLA, Audit & Etalase Kopibara `JSONB`):**
     * `app.sales_submissions`: Antrean intake & approval (`id`, `batch_id`, `baris`, `trx_id`, `tanggal`, `kota`, `produk`, `qty`, `harga_satuan`, `kanal`, `source_system`, `approval_status` [`PENDING`/`APPROVED`/`REJECTED`], `approved_by`, `ingested_at`, `synced_to_dwh_at`, `content_hash`).
     * `app.ref_kota`: Kamus 9 alias kota kanonik (`jakarta/jkt`, `bandung/bdg`, `surabaya/sby`, `medan`, `makassar/mks`).
     * `app.freshness`: Status keterkinian **6 tabel** (`raw_sales_transactions`, `stg_sales_transactions`, `gold_omzet_harian`, `mart_executive_kpi`, `mart_regional_sales`, `mart_product_sales`), `max_age_hours` (24), `row_count`, `dq_status`.
     * `app.audit_query`: Jejak audit chatbot (`id`, `waktu`, `kanal`, `pertanyaan`, `status`, `jawaban`, `query_dipakai` `jsonb`, `chart_url`).
     * **7 Tabel Storefront Kopibara `JSONB`** (`vm2-app-plane/postgres/init/03_initial_tables.sql`, `2026-12-13_add_shop_jsonb.sql`, `2026-12-13_rebrand_kopi_bara.sql`, & `2026-12-13_clean_kopibara_ids.sql`):
       * `app.shop_sellers`: 5 cabang resmi Kopibara (`kopibara-jakarta`..`kopibara-makassar`, nama tampil `Kopibara Jakarta`..`Kopibara Makassar`, `avatar_url = '/kopibara/logo.webp'`).
       * `app.shop_products`: 60 listing (`5 cabang × 12 produk`), kolom `is_core`, `tags jsonb`, `specs jsonb` + GIN index (`idx_shop_products_tags_gin`, `idx_shop_products_specs_gin`).
       * `app.shop_orders`: Order *single-branch* (`seller_id`, `kota`, `payment_method`: `SALDO_KOPIBARA`/`QRIS_KOPIBARA`/`VA_KOPIBARA`, `items jsonb` + GIN index `idx_shop_orders_items_gin`, status WAHA).
       * `app.shop_chat_threads` & `app.shop_chat_messages`: Percakapan buyer ↔ cabang (`UNIQUE (buyer_session_id, seller_id)`).
       * `app.shop_ai_chat_logs`: Riwayat `Tanya Kafi` (`matched_product_ids jsonb`, `filters_used jsonb`).
       * `app.shop_events`: Clickstream `metadata jsonb` dengan retensi 30 hari yang dibersihkan oleh FastAPI (`lifespan` & throttle periodik).

### B. Aturan Retensi `REJECTED` & Anti-Duplikat (`content_hash`)
Berlaku seragam pada FastAPI (`insert_transaction`, `batch_insert_csv_rows`) dan `dag_ad_hoc_csv_ingest` (mode `csv_path`/`inline_rows`), dengan partial unique index `uq_app_sales_sub_rejected_hash ON app.sales_submissions (content_hash) WHERE approval_status = 'REJECTED'`:
1. Baris berstatus `REJECTED` **disimpan permanen** di `app.sales_submissions` sebagai jejak audit (tidak pernah dihapus, dan tidak ditarik ke Bronze DuckDB).
2. `content_hash` dihitung dari SHA-256 hex atas payload ternormalisasi: `trim(lower(trx_id))|trim(tanggal)|trim(lower(kota))|trim(lower(produk))|trim(qty)|trim(harga_satuan)|trim(lower(kanal))`.
3. **Duplikat persis terhadap baris `REJECTED`** -> **SKIP** (status `REJECTED` utuh, nol baris baru).
4. **Perbaikan payload pada `trx_id` yang sebelumnya `REJECTED`** (case-insensitive `LOWER(TRIM(trx_id))`, `content_hash` berbeda) -> **UPDATE *in-place*** pada baris existing (`approval_status = 'PENDING'`, `approved_by = NULL`, `synced_to_dwh_at = NULL`, perbarui `content_hash` & `ingested_at`).
5. **Duplikat persis terhadap baris `PENDING`/`APPROVED` batch berbeda** -> **SKIP**; duplikat **di dalam satu batch baru yang sama** tetap diperbolehkan masuk untuk pengujian DQ Rules #1/#2.

### C. Database Roles (Least-Privilege di VM 2 `produck`)
`REVOKE CONNECT ON DATABASE produck FROM PUBLIC` diterapkan saat inisialisasi di `vm2-app-plane/postgres/init/02_create_schemas_and_roles.sh`:

| Role | Hak Akses di `produck` | Konsumen |
| :--- | :--- | :--- |
| **`role_airflow`** | `mart.*` (RW), `app.sales_submissions` (RW + sequence), `app.freshness` (R/Upsert), `app.ref_kota` (RO), **ditolak** pada `app.audit_query` dan seluruh `app.shop_*`. | Apache Airflow VM 1 (via Tailscale `:5432`) |
| **`role_fastapi`** | `app.*` (RW penuh + sequence termasuk `app.shop_*`, **hanya `USAGE` pada schema `app` tanpa `CREATE` DDL**), `rag.*` & `logistics.*`, **`mart.*` (SELECT ONLY)**. | FastAPI & n8n RW (`GANTI-ID-PG-RW`: `app.audit_query`, `app.freshness`, `rag.*`, `chat_memory.*`) di VM 2 lokal |
| **`role_readonly_mart`** | **Hanya `SELECT` pada `mart.*`, `app.freshness`, dan `app.shop_products`** (ditolak eksplisit di `app.users`, `app.audit_query`, `app.sales_submissions`, `app.ref_kota`, `rag.*`, dan tabel sensitif `app.shop_*`). | n8n MCP Server & Chatbot Kafi (`GANTI-ID-PG-RO`) |

*(Di VM 1, Postgres hanya memiliki DB `airflow_meta` dengan role tunggal `role_airflow`.)*

---

## 4. Alur Data, Pipeline ELT & Automation Workflows

### A. Operational Ingest & Approval (Lokal VM 2 `<1ms`)
1. Operator/Finance login lewat Caddy Basic Auth di `https://app.beesa.duckdns.org`, input transaksi manual (preset 12 produk Kopibara & 5 kanal `web`/`toko`/`marketplace`/`WhatsApp`/`POS`) atau upload CSV (`<= 10 MB`, `413` jika berlebih) ke `/api/v1/ingest/*` -> tersimpan ke `app.sales_submissions` (`PENDING`, dengan deduplikasi `content_hash`) dan memicu notifikasi Telegram divisi **Finance** (`pending_submission`).
2. `supervisor` (cabang terkait) atau `executive` meninjau di **Approval Queue** (`GET /api/v1/approvals` dengan pagination `limit`/`offset`, `PATCH /api/v1/approvals/{id}`, serta `PATCH /api/v1/approvals/bulk` untuk persetujuan/penolakan massal) -> status menjadi `APPROVED` atau `REJECTED` dan memicu notifikasi Telegram **Finance** (`approval_updated`).
3. **Seeder Historis (`scripts/seed_penjualan_raw.py`):** Script CLI idempoten untuk memuat seluruh **2.412 baris** `.draft/contoh/penjualan_raw.csv` (mempertahankan ~15 baris kotor DQ untuk pengujian 7 aturan DQ di DuckDB VM 1) ke `app.sales_submissions` (`source_system = 'seed_csv'`, default `APPROVED` oleh `seed_penjualan_raw`). Untuk upgrade volume `produck` yang sudah berjalan, jalankan migrasi SQL idempoten `2026-12-13_add_shop_jsonb.sql` → `2026-12-13_rebrand_kopi_bara.sql` → `2026-12-13_clean_kopibara_ids.sql` sebagai user `postgres`.

### B. Medallion ELT DuckDB & 7 Data Quality Rules (Airflow — VM 1 Azure)
DAG `dag_elt_sales_pipeline` berjalan `@hourly` (`max_active_runs=1`, default paused saat deploy awal VM 1, semua task DuckDB menggunakan pool **`duckdb_write_pool` (`slots=1`)**):

```text
extract_load_bronze >> transform_stg >> run_dq_checks >> data_quality_gate >> transform_mart >> publish_gold_and_freshness
```

1. `extract_load_bronze` (`ShortCircuitOperator`): Sinkron `app.ref_kota` & snapshot baris `APPROVED` dari VM 2 `app.sales_submissions` ke DuckDB `raw.*`; tandai `synced_to_dwh_at` di VM 2; berhenti bersih jika jumlah baris `APPROVED = 0`.
2. `transform_stg` (`stg_sales.sql` DuckDB): Cek tanggal WIB (`jakarta_today` dari Python `ZoneInfo`), karantina pelanggaran 7 aturan DQ ke `raw.karantina_penjualan` (+ retensi 30 hari), sinkronkan `stg.sales_transactions`.
3. `run_dq_checks` (`dq_checks.sql` DuckDB): Evaluasi **7 aturan DQ** (`trx_id_kosong`, `duplikat_trx_id`, `tanggal_tidak_valid`, `kota_tidak_dikenal`, `qty_tidak_valid`, `qty_outlier`, `harga_kosong`) ke `raw.dq_hasil` (`0 -> lolos`, `<= 2% -> peringatan`, `> 2% -> gagal`).
4. `data_quality_gate`: Jika ada aturan `'gagal'`, set `app.freshness.dq_status = 'gagal'` di VM 2 **tanpa menyentuh `mart.*`**, kirim POST alert ke `N8N_DQ_ALERT_URL` (`X-Webhook-Secret`), lalu gagalkan DAG (`AirflowException`).
5. `transform_mart` (`mart_executive_kpi.sql` + `mart_regional_sales.sql` DuckDB): Hitung ulang keempat tabel Gold di DuckDB lokal.
6. `publish_gold_and_freshness`: Salin atomik tabel `mart.*` + 8 baris `app.freshness` ke VM 2 `produck` dalam **1 transaksi Postgres tunggal** (pembaca di VM 2 tidak pernah melihat kondisi tabel kosong di tengah proses).

**`dag_ad_hoc_csv_ingest` (Pilihan A — Single Intake Plane di VM 2):** Ketiga mode (`batch_id`, `csv_path`, `inline_rows`) seluruhnya masuk/tercatat ke `app.sales_submissions` di VM 2 (tidak menulis langsung ke DuckDB) agar seluruh transaksi baru tetap tunduk pada kontrol Approval & anti-duplikat `REJECTED`.

### C. 7 Credentials & 13 Modular n8n Workflows (VM 2 AWS — SQLite)
**7 Credentials Wajib di n8n UI:**
1. `GANTI-ID-PG-RO` — PostgreSQL (`role_readonly_mart` ke `postgres-data:5432/produck`)
2. `GANTI-ID-PG-RW` — PostgreSQL (`role_fastapi` ke `postgres-data:5432/produck`)
3. `GANTI-ID-OPENAI` — OpenAI API (`gpt-6-luna`, `gpt-transcribe`, `gpt-4o-mini-tts`, `text-embedding-3-small`)
4. `GANTI-ID-TELEGRAM` — Telegram Bot API (`@BotFather`)
5. `GANTI-ID-GDRIVE` — Google Drive OAuth2 (`googleDriveOAuth2Api`, Custom Scope `drive.readonly`)
6. `GANTI-ID-WEBHOOK-SECRET` — Header Auth (`httpHeaderAuth`, header `X-Webhook-Secret` = `N8N_WEBHOOK_SECRET`)
7. `GANTI-ID-WAHA-APIKEY` — Header Auth (`httpHeaderAuth`, header `X-Api-Key` = `WAHA_API_KEY` untuk WAHA)

**13 Workflows (Seluruh Webhook & MCP Terproteksi, Loopback Internal `127.0.0.1:5678`, Terhubung ke Global `errorWorkflow`):**
| Workflow | Trigger / Endpoint | Auth & Fungsi |
| :--- | :--- | :--- |
| **`wf_mcp_server.json`** | MCP Server `/mcp/sales-data` | Terproteksi `X-Webhook-Secret`; 6 Postgres RO tools (`skema_gold`, `omzet_per_kota`, `omzet_per_kanal`, `bandingkan_kota`, `top_produk`, `cek_freshness`) via `role_readonly_mart` di `produck`. |
| **`wf_rag_search.json`** | Sub-workflow (`Execute Workflow`) | Fail-closed RBAC pgvector query (`$2 = ANY(allowed_roles)`); membatasi chunk vektor per peran pengguna (`umum`/`operator`/`supervisor`/`regional`/`executive`). |
| **`wf_rag_ingest_gdrive.json`** | `Schedule 7 hari`, Manual, `POST /webhook/rag-sync-gdrive` | `X-Webhook-Secret`; sinkronisasi & embedding `text-embedding-3-small` 5 folder Google Drive (`GANTI-ID-GDRIVE`) ke `rag.documents` & `rag.document_chunks`. |
| **`wf_tanya_data.json`** | `POST /webhook/tanya-data` | `X-Webhook-Secret`; Dual-branch Freshness Gate → AI Agent + `autoFix: true` Output Parsers + MCP Client + RAG `Cari Dokumen Perusahaan` → QuickChart (`#1E293B`/`#D97706`) → log `app.audit_query` (RW). |
| **`wf_tanya_suara.json`** | `POST /webhook/tanya-suara` | `X-Webhook-Secret`; STT `gpt-transcribe` (`language: id`, `.ogg`/`audio/ogg`) → `http://127.0.0.1:5678/webhook/tanya-data` → TTS `gpt-4o-mini-tts` (`alloy`/`opus`). |
| **`wf_entry_telegram.json`** | Telegram Trigger (`message`) | Allowlist `TELEGRAM_ALLOWED_CHAT_IDS` (silent drop di luar allowlist); private DM langsung proses teks/voice note; grup divisi hanya proses `/tanya` atau `@<bot_username>`, meneruskan `X-Webhook-Secret`. |
| **`wf_dashboard_api.json`** | `GET /webhook/sales-freshness`, `GET /webhook/sales-audit`, `POST /webhook/sales-demo-basi` | Ketiganya wajib `X-Webhook-Secret` (ditolak `401`/`403` tanpanya). |
| **`wf_pipeline_alert.json`** | `POST /webhook/pipeline-alert` | `X-Webhook-Secret`; mencatat ke Dashboard & meneruskan payload gagal DQ Airflow ke grup **Ops** Telegram (`$env.TELEGRAM_CHAT_ID_OPS \|\| $env.TELEGRAM_ALERT_CHAT_ID`). |
| **`wf_shop_waha_notify.json`** | `POST /webhook/shop-waha-notify` | `X-Webhook-Secret`; **khusus customer-facing** meneruskan event pembeli Kopibara (`order_paid`, `order_status_updated`) ke WAHA `http://waha:3000/api/sendText` (`GANTI-ID-WAHA-APIKEY`). |
| **`wf_telegram_division_notify.json`** | `POST /webhook/beesa-notify` | `X-Webhook-Secret`; **Beesa · Telegram Division Notifier** merutekan notifikasi internal HTML-escaped secara non-blocking ke 4 grup divisi + Executive DM (`order_paid`, `stock_low`, `order_status_updated`, `buyer_chat_message`, `pending_submission`, `approval_updated`, `elt_synced`). |
| **`wf_kafi_chatbot.json`** | `POST /webhook/kafi-chat` | `X-Webhook-Secret`; Chatbot Kafi AI Barista puitis (Kopibara Storefront) dengan memori percakapan `chat_memory.n8n_chat_histories`, tool RO `app.shop_products` (`GANTI-ID-PG-RO`), & `autoFix: true` Parser. |
| **`wf_mock_logistic.json`** | `POST /webhook/mock-logistic` | `X-Webhook-Secret`; menyimulasikan callback kurir 3PL (`PICKUP -> IN_TRANSIT -> DELIVERED`) kembali ke FastAPI `/api/v1/logistics/webhook`. |
| **`wf_n8n_error_handler.json`** | `Error Trigger` (Global `errorWorkflow`) | Menangkap error tak tertangani dari 12 workflow operasional, mencatat `workflow_error` ke Beesa Dashboard, dan mengirim detail + link eksekusi ke grup **Ops** Telegram (`GANTI-ID-TELEGRAM`). |

### D. Pemisahan WAHA Customer-Only vs Telegram Internal & Dual-Surface `:8089` / `:8088`
- **5 Cabang Resmi Kopibara × 12 Produk = 60 Listing** di 5 kota kanonik (`Jakarta`, `Bandung`, `Surabaya`, `Medan`, `Makassar`), disimpan di `app.shop_sellers` (`id` kanonik `kopibara-jakarta`..`kopibara-makassar`, `name` tampil `Kopibara Jakarta`..`Kopibara Makassar`, `avatar_url = '/kopibara/logo.webp'`) dan `app.shop_products` (kolom `is_core`, `tags jsonb`, `specs jsonb` + GIN index, aset `/kopibara/products/*.webp`):
  - **8 Produk Inti (`is_core = true`):** `Kopi Arabika 250g` (Rp 85.000), `Kopi Robusta 250g` (Rp 65.000), `Teh Melati 100g` (Rp 32.000), `Cokelat Bubuk 200g` (Rp 48.000), `Gula Aren Cair 500ml` (Rp 38.000), `Susu Oat 1L` (Rp 55.000), `Sirup Vanila 600ml` (Rp 62.000), `Cold Brew Botol 250ml` (Rp 28.000) — **100% identik** dengan `.draft/contoh/penjualan_raw.csv`.
  - **4 Produk Alat Seduh (`is_core = false`, kategori `Alat Seduh`):** `V60 Glass Dripper 02` (Rp 115.000), `French Press 600ml` (Rp 145.000), `Kertas Filter V60 (100 lbr)` (Rp 35.000), `Tumbler Kopibara Insulated 500ml` (Rp 185.000).
  - **Skenario Demo Surabaya:** Pada seed idempoten `kopibara_seed.py`, `SBY-ARB` dan `SBY-CLD` memiliki stok awal rendah (`4` dan `3`) sehingga checkout 1 unit langsung memicu alert internal **Ops + Sales** (`stock_low` `<= 5`) lewat Telegram (bukan ke WAHA pelanggan).
- **Etalase `:8089` / `kopibaraa.duckdns.org` — Pure Buyer Storefront:** Hanya mem-proxy `/api/v1/shop/*` (tanpa Basic Auth, tanpa *Seller View*, tanpa endpoint mutasi toko). Pembeli memilih 1 cabang (*single-branch cart* dengan Saldo simulasi `Rp 2.500.000` di `localStorage` `kopibara_saldo_v1` & sesi `kopibara_buyer_session`), berkonsultasi ke `Tanya Kafi`, atau chat cabang. Saat checkout (`POST /api/v1/shop/checkout`, No. WhatsApp wajib, metode `SALDO_KOPIBARA` / `QRIS_KOPIBARA` / `VA_KOPIBARA`), FastAPI menjalankan **1 transaksi ACID PostgreSQL**:
  1. Validasi seluruh item berasal dari **1 cabang** (`HTTP 400` jika lintas-cabang) dan decrement stok `app.shop_products` secara deterministik (`HTTP 409` rollback penuh jika stok kurang).
  2. Insert `app.shop_orders` (`dwh_synced = true`).
  3. Bridge ke `app.sales_submissions` (`kanal = 'web'`, `source_system = 'kopibara_web'`, `APPROVED` oleh `kopibara_auto` jika `qty <= 1000`, `PENDING` jika `qty > 1000`, plus `content_hash` SHA-256).
  4. Insert clickstream `app.shop_events` (`checkout`). Setelah `COMMIT`, FastAPI mengirim notifikasi non-blocking secara terpisah: **WAHA** (`order_paid` ke nomor WhatsApp pembeli) dan **Telegram** (`N8N_DIVISION_NOTIFY_WEBHOOK_URL` `order_paid` → Sales+CS, serta `stock_low` → Ops+Sales bila stok `<= 5`).
- **Beesa Control Center `:8088` / `app.beesa.duckdns.org` (Sidebar 3 Grup / 6 Modul):**
  - *Ringkasan & Analitik:* `Ringkasan Bisnis` (`/api/v1/dashboard/*`) & **`Tanya Data & Suara`** (`AnalyticsChatPage.tsx` memanggil `/api/v1/analytics/chat`, `/api/v1/analytics/voice`, dan `/api/v1/analytics/audit` yang diproksi aman oleh FastAPI ke n8n dengan `X-Webhook-Secret`).
  - *Operasional Toko:* **`Pesanan & Stok`** (`StoreManagementPage.tsx` via `/api/v1/store/*`: kelola stok/harga/produk `specs JSONB`, proses order `PAID→PACKED→SHIPPED→DELIVERED` + notif WAHA pembeli & Telegram CS) & **`Pesan Pelanggan`** (`CustomerChatPage.tsx` via `/api/v1/store/chat/*`).
  - *Pencatatan Penjualan:* `Input Penjualan` & `Persetujuan Data` (dengan pagination & Bulk Approve/Reject + notifikasi Telegram Finance).

---

## 5. User Scope & 4-Role RBAC (FastAPI + Frontend)

Akses web/API eksternal dilindungi **Caddy Basic Auth** + **`X-API-Key`** (disuntikkan Caddy pada same-origin `/api/*` di `app.<DOMAIN>`). Di level aplikasi, FastAPI menerapkan 4-role RBAC lewat header `X-User-Scope` & `X-Branch-Id`:

* **`executive`**: Boleh `X-Branch-Id: ALL` (atau cabang konkret).
* **`supervisor`, `operator`, `regional`**: **Wajib** menyertakan cabang konkret (`Jakarta`, `Bandung`, `Surabaya`, `Medan`, `Makassar`); `ALL` atau kosong ditolak **HTTP `400`**.

| Role (`X-User-Scope`) | Branch Scope (`X-Branch-Id`) | Ingest (`POST /ingest/*`) | View Approvals (`GET /approvals`) | Approve / Reject (`PATCH /approvals/{id}` & `/bulk`) | Store & Chat (`/api/v1/store/*`) | Ops Dashboard & AI Analytics (`/dashboard/*`, `/analytics/*`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`executive`** | `ALL` atau cabang | Semua cabang | Semua cabang | Semua cabang | Semua cabang | Global (`ALL`) / filter kota + AI Tanya Data/Suara |
| **`supervisor`** | Cabang konkret | Sesuai cabang | Sesuai cabang | Sesuai cabang | Sesuai cabang | Terbatas cabang + AI Tanya Data/Suara |
| **`operator`** | Cabang konkret | Sesuai cabang | Sesuai cabang (Read-Only) | Ditolak (`403`) | Sesuai cabang | Terbatas cabang + AI Tanya Data/Suara |
| **`regional`** | Cabang konkret | Ditolak (`403`) | Ditolak (`403`) | Ditolak (`403`) | Ditolak (`403`) | Terbatas cabang + AI Tanya Data/Suara |

---

## 6. Observability, SLA Freshness & Runbook Skrip (`scripts/`)

### Observability (`https://status.beesa.duckdns.org` -> VM 1 Kuma `:3001`)
* Uptime Kuma di VM 1 memantau:
  * `https://api.<DOMAIN>/health/pipeline` (publik tanpa Basic Auth; `200` bila `postgres-data` terhubung, seluruh 6 tabel termasuk `gold_omzet_harian` dalam SLA 24 jam, dan `dq_status != 'gagal'`; selain itu `503` ter-sanitasi).
  * `https://n8n.<DOMAIN>/healthz` (`200`), `https://app.<DOMAIN>`, `https://<SHOP_DOMAIN>`, dan `https://shop.<SHOP_DOMAIN>`.
  * TCP Tailscale `<VM2_TAILSCALE_IP>:5432`, `http://airflow-webserver:8080/health`, `http://airflow-scheduler:8974/health`, TCP `postgres:5432`.
* Alert dikirim **langsung ke grup Ops Telegram dari Uptime Kuma VM 1** (out-of-band).

### Runbook Operasional (`scripts/`)
| Script | Target / Fungsi |
| :--- | :--- |
| **`scripts/generate-secrets.sh`** | Generate password DB terpisah VM 1 (`airflow_meta`) & VM 2 (`produck`), key Fernet, N8N key, `API_KEY`, `WAHA_API_KEY`, `WAHA_DASHBOARD_PASSWORD`, dan bcrypt hash Caddy (`$$`). Mendukung `--write-env`, `--vm1-only`, `--vm1-ip`, `--vm2-ip`, `--domain`, `--shop-domain`, `--force`, serta otomatis menyetel `CORS_ORIGINS` dua domain. |
| **`scripts/bootstrap-vm1-azure.sh`** | Bootstrap Azure VM 1: swap 4 GB, WIB, Docker, Tailscale, `docker.service.d/tailscale.conf`, `ip_forward=1`, dan UFW (`22/tcp`, `8080/3001` khusus `tailscale0`, eksplisit `deny 5432/8080/3001`, route Docker→Tailscale). |
| **`scripts/bootstrap-vm2-aws.sh`** | Bootstrap AWS VM 2: swap 4 GB, WIB, Docker, Tailscale, `docker.service.d/tailscale.conf`, `ip_forward=1`, UFW (`22`, `80`, `443/tcp+udp`, `5432/tcp` khusus `tailscale0` + `deny 5432` publik, route Docker→Tailscale), mendukung `--domain` & `--shop-domain` + panduan SSH tunnel WAHA QR (`127.0.0.1:3000`). |
| **`scripts/seed_penjualan_raw.py`** | Seeder CLI idempoten yang memuat seluruh **2.412 baris** `.draft/contoh/penjualan_raw.csv` (termasuk sampel kotor DQ) ke `app.sales_submissions` dengan `content_hash` SHA-256 (`--status APPROVED|PENDING`, `--dsn`, `--csv`). |
| **`vm2-app-plane/postgres/migrations/2026-12-13_add_shop_jsonb.sql`** | Migrasi SQL idempoten untuk volume `produck` existing: membuat 7 tabel `app.shop_*` `JSONB` + index GIN dan least-privilege `REVOKE`/`GRANT` untuk `role_fastapi`. |
| **`vm2-app-plane/postgres/migrations/2026-12-13_rebrand_kopi_bara.sql`** | Migrasi idempoten rebrand Kopibara pada `produck` existing (`5` cabang `Kopibara *`, `/kopibara/logo.webp`, `/kopibara/products/*.webp`, kategori `Alat Seduh`, `Tumbler Kopibara Insulated 500ml`, tanpa `DELETE`). |
| **`vm2-app-plane/postgres/migrations/2026-12-13_clean_kopibara_ids.sql`** | Migrasi idempoten FK-safe ke seller ID kanonik `kopibara-*` dan metode pembayaran `*_KOPIBARA` pada database `produck` lokal yang sudah terisi. |
| **`scripts/smoke-test.sh`** | Verifikasi VM 1 Tailscale (`8080/health` & `3001`), VM 2 Tailscale (`--vm2-ip` `:5432`), mode cloud (`<SHOP_DOMAIN>`, `shop.<SHOP_DOMAIN>`, `308` redirect `<DOMAIN>` → `app.<DOMAIN>`, `api.`, `airflow.`, `status.`, `n8n./healthz`, 5 seller ID `kopibara-*`) dan mode `--local` (`:8089` public Kopibara Storefront & `/kopibara/*.webp`, `:8088` Beesa Control Center + RBAC `403`/`200`, `:8000` `X-API-Key` `401`, `:5679` n8n `/healthz`, `:3002` `vm2-waha` `/ping` bila aktif, serta isolasi `/api/v1/store/orders` dari `:8089`/`kopibaraa.`). |
