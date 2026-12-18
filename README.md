# Beesa Omnichannel Platform & Kopibara Storefront

Multi-cloud **2-VM** decoupled Medallion pipeline, independent serving & operational Control Center (**Beesa**), public buyer storefront (**Kopibara**), RBAC vector RAG, WhatsApp customer notifications (**WAHA**), and AI-powered Telegram/Voice analytics engineered for strict **4 GB RAM + 4 GB Swap** per VM (`Asia/Jakarta` / WIB).

- **VM 1 — Data & Monitoring Plane (`vm1-data-plane/`, Azure VM `indonesiacentral`):** PostgreSQL 15 (`airflow_meta` ONLY, internal-only Docker bridge) + Apache Airflow 2.9.3 (`LocalExecutor`) + **Embedded DuckDB 1.1.3** Medallion (`raw -> stg -> 7 DQ Rules & DQ Gate (>2%) -> mart`), atomic Postgres publisher to VM 2, and **Uptime Kuma 1.23.17** (`:3001` Tailscale-only, out-of-band Telegram alerting to Ops group).
- **VM 2 — App & Serving Plane (`vm2-app-plane/`, AWS EC2 `ap-southeast-3` + Static Elastic IP, `2688m` / `2.688 MiB` total steady RAM across 5 containers):**
  - **Caddy 2.11.9 (`128m`):** Sole public `80/443` gateway with dual-domain Auto-SSL for **`beesa.duckdns.org`** (root `308` redirect → `app.`, Basic Auth on `app.`/`api.`/`airflow.`) and **`kopibaraa.duckdns.org`** (public `kopibaraa.` & `shop.kopibaraa.` Kopibara Pure Buyer storefront without Basic Auth, proxying `/api/v1/shop/*` only), serving static React/Vite builds from `/srv/frontend`, injecting `X-API-Key` on same-origin `/api/*`, and Tailscale proxies to VM 1 `status.` & `airflow.`.
  - **FastAPI (`512m`):** Beesa Control Center 6 modules (`Ringkasan Bisnis`, `Tanya Data & Suara` `/api/v1/analytics/*`, RBAC-protected `/api/v1/store/*`, `Pesan Pelanggan`, `Input Penjualan`, `Persetujuan Data` + Bulk Approve), Kopibara Pure Buyer `/api/v1/shop/*` + single-transaction ACID checkout, customer-only WAHA hook, and non-blocking `N8N_DIVISION_NOTIFY_WEBHOOK_URL` (`beesa-notify`).
  - **n8n 2.50.10 (`1024m`, SQLite local):** **13 modular workflows** protected by `X-Webhook-Secret`, including MCP Read-Only Data, Agent Tanya Data/Suara + RBAC RAG (`Schedule 7 hari`), Chatbot Kafi, Mock 3PL, internal 4-division + Executive Telegram notifications, customer-only WAHA notifier, and centralized Global Error Handler (`errorWorkflow`).
  - **WAHA (`512m`, `devlikeapro/waha:latest` `NOWEB`):** Internal `http://waha:3000` (`127.0.0.1:3000` prod via SSH tunnel / `127.0.0.1:3002` local override), strictly **customer-facing** (`order_paid`, `order_status_updated`).
  - **PostgreSQL 15 Serving & Storefront DB (`produck`, `512m`):** Contains **ONLY** `mart.*` & `app.*` (including 7 `app.shop_*` `JSONB` tables for 5 Kopibara branches `kopibara-*` × 12 SKUs = 60 listings, physically zero `raw`/`stg` schemas).

See [Arsitektur.md](Arsitektur.md) for the **single source of truth** technical blueprint, data contracts, security posture, and resource budgets.

---

## Directory Overview

```text
.
├── .gitignore                                 # Excludes .env, *.pem, *.key, runtime artifacts
├── README.md
├── guideline.md                               # Conflict-free local-first test & staggered cloud runbook
├── Arsitektur.md                              # Single Source of Truth technical blueprint
├── AGENT/
│   └── arsitektur_sistem.md                   # Agent execution summary (aligned with Arsitektur.md)
├── scripts/
│   ├── bootstrap-vm1-azure.sh                 # Swap 4GB, Docker, Tailscale, drop-in, UFW 8080/3001 tailscale0
│   ├── bootstrap-vm2-aws.sh                   # Swap 4GB, Docker, Tailscale, drop-in, UFW 80/443 + 5432 tailscale0, dual-domain
│   ├── generate-secrets.sh                    # Split VM1/VM2 secrets (produck), WAHA keys, Fernet, bcrypt ($$), --shop-domain
│   ├── seed_penjualan_raw.py                  # Idempotent CLI seeder for 2,412 CSV rows (preserving DQ samples)
│   └── smoke-test.sh                          # Tailscale VM1/VM2 + dual-domain HTTPS/local checks (Beesa + Kopibara + WAHA)
├── vm1-data-plane/
│   ├── .dockerignore                          # Excludes *.pem (produck_key.pem), logs, runtime data
│   ├── docker-compose.yml                     # Postgres (airflow_meta internal) + Airflow DuckDB + Uptime Kuma
│   ├── .env.example
│   ├── postgres/init/
│   │   ├── 01_create_databases.sql            # airflow_meta only
│   │   └── 02_create_schemas_and_roles.sh     # role_airflow only
│   ├── tests/
│   │   └── test_medallion_pipeline.py         # DuckDB Medallion + REJECTED anti-dup + ad-hoc Pilihan A tests
│   └── airflow/
│       ├── Dockerfile                         # apache/airflow:2.9.3-python3.11 + duckdb==1.1.3
│       ├── .dockerignore
│       ├── dags/
│       │   ├── medallion_utils.py             # DuckDB Medallion engine, content_hash, atomic VM2 `produck` publisher
│       │   ├── dag_elt_sales_pipeline.py      # extract -> stg -> dq -> gate -> mart -> publish_gold_and_freshness
│       │   └── dag_ad_hoc_csv_ingest.py       # Pilihan A: all modes target VM 2 `app.sales_submissions`
│       └── sql/
│           ├── init_medallion.sql             # DuckDB Bronze/Silver/DQ/Mart tables
│           ├── stg_sales.sql                  # WIB check, dedup, quarantine (30d retention), sync stg
│           ├── dq_checks.sql                  # 7 DQ rules (>2% threshold) -> raw.dq_hasil
│           ├── mart_executive_kpi.sql         # mart.executive_kpi & mart.gold_omzet_harian (DuckDB)
│           └── mart_regional_sales.sql        # mart.regional_sales & mart.product_sales (DuckDB)
└── vm2-app-plane/
    ├── .dockerignore                          # Excludes *.pem (key-n8n-ec2.pem), dist, node_modules, backend/n8n/pg
    ├── docker-compose.yml                     # postgres-data (`produck` + JSONB) + Caddy/React + FastAPI + n8n + WAHA (`2688m` total)
    ├── .env.example
    ├── postgres/
    │   ├── init/
    │   │   ├── 01_create_databases.sql        # `produck` only
    │   │   ├── 02_create_schemas_and_roles.sh # ONLY `mart` & `app` schemas + role_airflow/fastapi/readonly_mart
    │   │   └── 03_initial_tables.sql          # mart.*, app.sales_submissions, ref_kota, freshness, audit_query, 7 app.shop_* JSONB
    │   └── migrations/
    │       ├── 2026-12-13_add_shop_jsonb.sql      # Idempotent upgrade for existing `produck` volumes
    │       ├── 2026-12-13_rebrand_kopi_bara.sql   # Idempotent Kopibara rebrand migration for live `produck`
    │       ├── 2026-12-13_clean_kopibara_ids.sql  # Idempotent FK-safe migration to canonical `kopibara-*` IDs & `*_KOPIBARA`
    │       └── 2026-12-15_add_rag_pgvector.sql    # Idempotent `vector` extension, `rag.*` tables/HNSW/GIN, & `app.audit_query` RBAC cols
    ├── caddy/
    │   ├── Dockerfile                         # Multi-stage node:20-alpine React build -> caddy:2.11.9-alpine /srv/frontend
    │   └── Caddyfile                          # Dual-domain Auto-SSL, public `kopibaraa.`, 308 root redirect, Basic Auth `app.`/`api.`/`airflow.`
    ├── backend-fastapi/                       # Non-root FastAPI (Beesa Control Center, RBAC Store/Analytics, Kopibara Buyer API + WAHA + Beesa Notify)
    │   └── tests/                             # test_sales_service.py, test_shop_service.py, test_store_and_analytics.py, test_rag_gdrive.py, ...
    ├── frontend-ops/                          # React/Vite/Tailwind source (Beesa Control Center `/beesa/*.svg` + Kopibara Storefront `/kopibara/*.webp`)
    └── n8n/workflows/                         # 13 modular workflows (X-Webhook-Secret auth, 127.0.0.1 loopback, `produck`, WAHA, 4-div Telegram, RBAC RAG, Global Error Handler)
        ├── wf_mcp_server.json                 # Protected MCP Server (/mcp/sales-data) with RO Postgres tools
        ├── wf_rag_search.json                 # Sub-workflow RBAC pgvector retrieval (`$2 = ANY(allowed_roles)`)
        ├── wf_rag_ingest_gdrive.json          # Manual / Schedule 7 hari / POST /webhook/rag-sync-gdrive Google Drive 5-folder sync
        ├── wf_tanya_data.json                 # POST /webhook/tanya-data (Dual-branch Freshness Gate + autoFix Parser + MCP + RAG `Cari Dokumen Perusahaan`)
        ├── wf_tanya_suara.json                # POST /webhook/tanya-suara (gpt-transcribe -> tanya-data -> gpt-4o-mini-tts)
        ├── wf_entry_telegram.json             # Telegram Trigger (allowlist + private DM vs group /tanya/@mention guard)
        ├── wf_dashboard_api.json              # Protected GET sales-freshness, GET sales-audit, POST sales-demo-basi
        ├── wf_pipeline_alert.json             # POST /webhook/pipeline-alert -> Airflow DQ failure alert to Telegram Ops group
        ├── wf_shop_waha_notify.json           # POST /webhook/shop-waha-notify -> Customer-only WAHA WhatsApp notifications
        ├── wf_telegram_division_notify.json   # POST /webhook/beesa-notify -> Internal 4-division + Executive Telegram notifications
        ├── wf_kafi_chatbot.json              # POST /webhook/kafi-chat -> Kopibara Chatbot Kafi AI Barista (pg RO + chat_memory)
        ├── wf_mock_logistic.json              # POST /webhook/mock-logistic -> Simulated 3PL courier progression (PICKUP -> DELIVERED)
        └── wf_n8n_error_handler.json          # Error Trigger -> Beesa Dashboard `workflow_error` + Telegram Ops global alert
```

---

## 1. Staggered Clean-Slate Rollout & Secrets (`scripts/generate-secrets.sh`)

Generate split Postgres passwords for VM 1 (`airflow_meta`) and VM 2 (`produck`), Airflow keys, N8N key, `API_KEY`, `WAHA_API_KEY`, `WAHA_DASHBOARD_PASSWORD`, and Caddy bcrypt hash (`$` → `$$` escaped for Docker Compose `.env`):

```bash
# Dry-run (safe default — prints to stdout without writing files)
./scripts/generate-secrets.sh --domain beesa.duckdns.org --shop-domain kopibaraa.duckdns.org

# Write both vm1-data-plane/.env and vm2-app-plane/.env (chmod 600) with matching pairing secrets
./scripts/generate-secrets.sh \
  --write-env \
  --domain beesa.duckdns.org \
  --shop-domain kopibaraa.duckdns.org \
  --vm1-ip <VM1_TAILSCALE_IP> \
  --vm2-ip <VM2_TAILSCALE_IP> \
  --ops-user opsadmin

# Or standalone VM 1 `.env` generation first (prints the 3 shared pairing secrets to copy into VM 2 later)
./scripts/generate-secrets.sh --write-env --vm1-only --domain beesa.duckdns.org --vm1-ip <VM1_TAILSCALE_IP>
```

> **Important:**
> - Keep `OPS_BASIC_AUTH_PASSWORD` and `WAHA_DASHBOARD_PASSWORD` in your password manager—only `OPS_BASIC_AUTH_HASH` (escaped bcrypt hash) is written to `vm2-app-plane/.env`.
> - 3 pairing secrets must match between VM 1 & VM 2:
>   1. `VM1 VM2_DWH_DB_PASSWORD` == `VM2 AIRFLOW_DB_PASSWORD` (`role_airflow` on `produck`)
>   2. `VM1 AIRFLOW_WWW_USER_PASSWORD` == `VM2 AIRFLOW_PASSWORD` (Airflow REST API trigger)
>   3. `VM1 N8N_WEBHOOK_SECRET` == `VM2 N8N_WEBHOOK_SECRET` (`X-Webhook-Secret`)

---

## 2. Provision & Deploy VM 1 — Azure Data & Monitoring Plane (`indonesiacentral`)

1. **Azure Networking (NSG):** Ensure VM 1's Azure NSG allows `22/tcp` (restricted to your admin IP) and **NEVER exposes `5432`, `8080`, or `3001` to `0.0.0.0/0`**.
2. **Run bootstrap on Azure VM 1** (4 GB swap with `vm.swappiness=10`, WIB timezone, Docker + Compose v2, Tailscale, systemd drop-in `docker.service.d/tailscale.conf`, `ip_forward=1`, UFW allowing `8080`/`3001` strictly on `tailscale0`, and explicitly denying public `5432`/`8080`/`3001`):
   ```bash
   sudo ./scripts/bootstrap-vm1-azure.sh
   sudo tailscale up
   tailscale ip -4
   ```
   *(Optional hardening after VM 2's Tailscale IP is known: re-run `sudo ./scripts/bootstrap-vm1-azure.sh --vm2-ip <VM2_TAILSCALE_IP>`.)*
3. **Configure `vm1-data-plane/.env` and start VM 1:**
   - Keep `vm1-data-plane/produck_key.pem` local only (excluded by `.gitignore` & `.dockerignore`).
   - `AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=True` prevents connection errors on VM 1 before VM 2 is ready; unpause DAGs in Airflow UI once VM 2 (`produck`) is live over Tailscale.
   ```bash
   cd vm1-data-plane
   chmod 600 .env
   docker compose up -d --build
   docker compose ps
   ```
   Direct Tailscale UI access before VM 2 Caddy is live: Airflow at `http://<VM1_TAILSCALE_IP>:8080` and Uptime Kuma at `http://<VM1_TAILSCALE_IP>:3001`.

---

## 3. Provision & Deploy VM 2 — AWS App & Serving Plane (`ap-southeast-3`)

> For local-first build & verification before AWS deployment (using non-conflicting host ports `8088`, `8089`, `8000`, `5679`, `3002`, `5432`), see [guideline.md](guideline.md).

1. **AWS Region Opt-In, Elastic IP & Security Group:**
   - Enable **Asia Pacific (Jakarta) `ap-southeast-3`** in **AWS Console → Account Settings → Regions**.
   - Attach a static **AWS Elastic IP (EIP)** to EC2 VM 2.
   - Allow inbound `22/tcp` (admin IP only), `80/tcp`, `443/tcp`, and `443/udp` (HTTP/3). **NEVER expose `5432`, `8000`, `5678`, `3000`, or `3001` publicly.**
2. **DuckDNS Dual-Domain Setup (`beesa.duckdns.org` & `kopibaraa.duckdns.org`):**
   - Point both `beesa.duckdns.org` and `kopibaraa.duckdns.org` to VM 2's Elastic IP. Verify propagation:
     ```bash
     dig +short beesa.duckdns.org app.beesa.duckdns.org api.beesa.duckdns.org n8n.beesa.duckdns.org status.beesa.duckdns.org airflow.beesa.duckdns.org kopibaraa.duckdns.org shop.kopibaraa.duckdns.org
     ```
3. **Run bootstrap on AWS EC2 VM 2** (4 GB swap, WIB timezone, Docker + Compose v2, Tailscale, `docker.service.d/tailscale.conf`, UFW `22`/`80`/`443/tcp+udp`, `5432/tcp` strictly on `tailscale0` + public `deny 5432/tcp`, and Docker→Tailscale forwarding):
   ```bash
   sudo ./scripts/bootstrap-vm2-aws.sh --domain beesa.duckdns.org --shop-domain kopibaraa.duckdns.org --vm1-ip <VM1_TAILSCALE_IP>
   sudo tailscale up
   tailscale ip -4
   tailscale ping <VM1_TAILSCALE_IP>
   ```
4. **Configure `vm2-app-plane/.env` and start VM 2:**
   - Ensure `DOMAIN=beesa.duckdns.org`, `SHOP_DOMAIN=kopibaraa.duckdns.org`, `CORS_ORIGINS` (covering both Beesa & Kopibara origins), `POSTGRES_PASSWORD`, `AIRFLOW_DB_PASSWORD` (matching VM 1 `VM2_DWH_DB_PASSWORD`), `FASTAPI_DB_PASSWORD`, `READONLY_MART_DB_PASSWORD`, `DATABASE_URL` (`@postgres-data:5432/produck`), `VM1_TAILSCALE_IP`, `VM2_TAILSCALE_IP`, `AIRFLOW_API_URL`, `AIRFLOW_PASSWORD`, `API_KEY`, `OPS_BASIC_AUTH_HASH` (`$$`), `N8N_ENCRYPTION_KEY`, `N8N_WEBHOOK_SECRET`, `N8N_BASE_URL=http://n8n:5678`, `N8N_DIVISION_NOTIFY_WEBHOOK_URL=http://n8n:5678/webhook/beesa-notify`, `WAHA_API_URL=http://waha:3000`, `WAHA_API_KEY`, `WAHA_DASHBOARD_USERNAME=beesa`, `WAHA_DASHBOARD_PASSWORD`, `GDRIVE_RAG_ROOT_FOLDER_ID` (Drive root containing `umum`/`operator`/`supervisor`/`regional`/`executive`), `TELEGRAM_ALERT_CHAT_ID`, `TELEGRAM_CHAT_ID_OPS/SALES/CS/FINANCE/EXECUTIVE`, `TELEGRAM_ALLOWED_CHAT_IDS`, and `TELEGRAM_BOT_USERNAME` are set.
   - If upgrading an existing `postgres_data` volume from earlier schemas, run the idempotent migrations first (`2026-12-13_add_shop_jsonb.sql` → `2026-12-13_rebrand_kopi_bara.sql` → `2026-12-13_clean_kopibara_ids.sql` → `2026-12-15_add_rag_pgvector.sql`).
   ```bash
   cd vm2-app-plane
   chmod 600 .env
   docker compose up -d --build --remove-orphans
   docker compose ps
   docker compose logs -f caddy
   ```
   - Pair WAHA WhatsApp QR securely via SSH tunnel (port `3000` stays bound to `127.0.0.1` only):
     ```bash
     ssh -i vm2-app-plane/key-n8n-ec2.pem -L 3000:127.0.0.1:3000 ubuntu@<VM2_ELASTIC_IP>
     # Open http://127.0.0.1:3000/dashboard in your local browser to scan the QR code
     ```

   Optionally seed the 2,412 historical sales rows (including intentional DQ test rows from `.draft/contoh/penjualan_raw.csv`) idempotently via the container network (`vm2-app-plane-fastapi` already includes `asyncpg` and reaches internal `postgres-data:5432` via `DATABASE_URL` in `vm2-app-plane/.env`):
   ```bash
   # Run from repository root after the vm2-app-plane stack is healthy
   docker compose -f vm2-app-plane/docker-compose.yml run --rm --no-deps \
     -v "$(pwd)/scripts:/seed/scripts:ro" \
     -v "$(pwd)/.draft:/seed/.draft:ro" \
     fastapi python /seed/scripts/seed_penjualan_raw.py \
       --csv /seed/.draft/contoh/penjualan_raw.csv
   ```
   *(If invoking `python3 scripts/seed_penjualan_raw.py` directly from the host instead of the container network, ensure `asyncpg` is installed and pass `--dsn "postgresql://role_fastapi:<FASTAPI_DB_PASSWORD>@${VM2_TAILSCALE_IP}:5432/produck"` in VM 2 production, or `127.0.0.1:5432` in local mode.)*

---

## 4. Post-Deployment Setup

### A. n8n Credentials & Workflow Import (`https://n8n.beesa.duckdns.org`)

1. **Create 7 Credentials in n8n UI** (connecting RO/RW locally to `postgres-data:5432/produck`, WAHA API Key, plus Google Drive readonly OAuth2):
   | Placeholder ID | Credential Type | Target / Configuration |
   | :--- | :--- | :--- |
   | `GANTI-ID-PG-RW` | PostgreSQL | Host `postgres-data:5432`, DB `produck`, User `role_fastapi` (`app.audit_query`, `app.freshness`, `rag.*`, `chat_memory.*`) |
   | `GANTI-ID-PG-RO` | PostgreSQL | Host `postgres-data:5432`, DB `produck`, User `role_readonly_mart` (SELECT ONLY on `mart.*`, `app.freshness`, & `app.shop_products`) |
   | `GANTI-ID-OPENAI` | OpenAI API | API key supporting `gpt-6-luna`, `gpt-transcribe`, `gpt-4o-mini-tts`, and `text-embedding-3-small` |
   | `GANTI-ID-TELEGRAM` | Telegram API | Bot token from `@BotFather` |
   | `GANTI-ID-GDRIVE` | Google Drive OAuth2 (`googleDriveOAuth2Api`) | Enable **Custom Scopes**: `https://www.googleapis.com/auth/drive.readonly` (used by `wf_rag_ingest_gdrive.json`) |
   | `GANTI-ID-WEBHOOK-SECRET` | Header Auth (`httpHeaderAuth`) | Header Name: `X-Webhook-Secret`, Value: `<N8N_WEBHOOK_SECRET>` (matching VM 1 `.env`) |
   | `GANTI-ID-WAHA-APIKEY` | Header Auth (`httpHeaderAuth`) | Header Name: `X-Api-Key`, Value: `<WAHA_API_KEY>` (used by `wf_shop_waha_notify.json` calling `http://waha:3000`) |

2. **Import & activate all 13 workflow JSONs** from `vm2-app-plane/n8n/workflows/`:
   - Import & publish `wf_n8n_error_handler.json`, `wf_mcp_server.json`, & `wf_rag_search.json` first, copy the created `wf_n8n_error_handler` ID into `GANTI-ID-WF-ERROR-HANDLER` (`settings.errorWorkflow` on all 12 operational workflows) and `wf_rag_search` ID into node `Cari Dokumen Perusahaan` (`GANTI-ID-WF-RAG-SEARCH`) of `wf_tanya_data.json`, then import & publish `wf_rag_ingest_gdrive.json` (`Schedule 7 hari`), `wf_tanya_data`, `wf_tanya_suara`, `wf_entry_telegram`, `wf_dashboard_api`, `wf_pipeline_alert`, `wf_shop_waha_notify`, `wf_telegram_division_notify`, `wf_kafi_chatbot`, and `wf_mock_logistic`.
   - Test Drive sync manually via UI or webhook:
     ```bash
     curl -fsS -X POST "https://n8n.<DOMAIN>/webhook/rag-sync-gdrive" -H "X-Webhook-Secret: <N8N_WEBHOOK_SECRET>" -H "Content-Type: application/json" -d '{"force_reindex":true}'
     ```

### B. Uptime Kuma Monitors on VM 1 (`https://status.beesa.duckdns.org`)

Configure an **out-of-band Telegram Bot Notification** directly in Uptime Kuma VM 1 pointing to the **Ops Telegram group** (bypassing n8n VM 2), plus monitors for:
- `https://api.<DOMAIN>/health/pipeline` — Expected HTTP `200` (public, returns `503` if `postgres-data` is down, stale beyond 24h SLA, or `dq_status = 'gagal'`)
- `https://n8n.<DOMAIN>/healthz` — Expected HTTP `200`
- `https://app.<DOMAIN>` — HTTP `200` (with Basic Auth) or `401`
- `https://<SHOP_DOMAIN>` & `https://shop.<SHOP_DOMAIN>` — Expected HTTP `200`
- TCP `<VM2_TAILSCALE_IP>:5432` (Tailscale Serving Postgres reachability)
- Internal VM 1 checks: `http://airflow-webserver:8080/health`, `http://airflow-scheduler:8974/health`, TCP `postgres:5432`

### C. End-to-End Smoke Test (`scripts/smoke-test.sh`)

```bash
./scripts/smoke-test.sh \
  --vm1-ip <VM1_TAILSCALE_IP> \
  --vm2-ip <VM2_TAILSCALE_IP> \
  --domain beesa.duckdns.org \
  --shop-domain kopibaraa.duckdns.org \
  --ops-user opsadmin \
  --ops-pass '<OPS_BASIC_AUTH_PASSWORD>' \
  --webhook-secret '<N8N_WEBHOOK_SECRET>'
```

This verifies VM 1 Airflow (`:8080/health`) & Kuma (`:3001/`), VM 2 Serving Postgres (`:5432`), public `https://kopibaraa.duckdns.org` & `https://shop.kopibaraa.duckdns.org` Kopibara storefront (`/api/v1/shop/sellers` with 5 canonical `kopibara-*` IDs, `/api/v1/shop/products?kota=Surabaya`, `/kopibara/*.webp`, and non-exposure of `/api/v1/store/orders`), `https://beesa.duckdns.org/` `308` redirect to `https://app.beesa.duckdns.org/`, `https://app.` & `https://airflow.` Basic Auth + same-origin proxy (`X-User-Scope` `regional` `403` vs `executive` `200` on `/api/v1/store/orders`), `https://api./health/pipeline` public JSON, `https://n8n./healthz`, `https://status.`, and `POST /webhook/sales-demo-basi` rejection (`401`/`403`) without `X-Webhook-Secret` (also supports `--local` for `:8088`/`:8089`/`:8000`/`:5679`/`:3002` verification).

### D. Beesa Control Center (`app.beesa.`) & Etalase Kopibara (`kopibaraa.`)

- **Public Storefront (`https://kopibaraa.duckdns.org` / `https://shop.kopibaraa.duckdns.org` / `:8089` local):** Pure Buyer experience across 5 official Kopibara branches (`kopibara-jakarta`..`kopibara-makassar`) × 12 SKUs (8 core CSV products + 4 `Alat Seduh` SKUs incl. `Tumbler Kopibara Insulated 500ml`), single-branch cart, simulated Saldo (`Rp 2.500.000`), live branch chat, and `Tanya Kafi`. Checkout (`SALDO_KOPIBARA` / `QRIS_KOPIBARA` / `VA_KOPIBARA`) runs in a single ACID PostgreSQL transaction bridging into `app.sales_submissions` (`kanal = 'web'`, `source_system = 'kopibara_web'`), sending **WAHA** WhatsApp updates solely to the buyer while routing internal `order_paid` / `stock_low` alerts to **Telegram** (`Sales`, `CS`, `Ops`).
- **Beesa Control Center (`https://app.beesa.duckdns.org` / `:8088` local):** 3-group / 6-module sidebar (`Ringkasan Bisnis`, `Tanya Data & Suara` via `/api/v1/analytics/*`, `Pesanan & Stok` via `/api/v1/store/*`, `Pesan Pelanggan`, `Input Penjualan`, and `Persetujuan Data` with pagination & Bulk Approve/Reject) enforcing 4-role RBAC (`regional` gets `403` on `/api/v1/store/*`, `/api/v1/ingest/*`, and `/api/v1/approvals/*`). Unpause `dag_elt_sales_pipeline` in `https://airflow.beesa.duckdns.org` and run the ELT cycle so `/health/pipeline` transitions to `200 healthy`.
