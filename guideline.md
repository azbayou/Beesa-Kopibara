# Guideline Build Lokal & Deploy Cloud — VM 1 (Azure) & VM 2 (AWS)

Panduan praktis untuk:
1. **Deploy VM 1 lebih dulu ke Azure (`indonesiacentral`)** — Data & Monitoring Plane (`airflow_meta`, Embedded DuckDB, Uptime Kuma) dengan DAG paused default sampai VM 2 siap.
2. **Build & uji VM 2 di lokal terlebih dahulu** (standalone maupun mode *hybrid* terhubung ke Azure VM 1 lewat Tailscale) memakai **port bebas bentrok**, sebelum deploy ke **AWS EC2 (`ap-southeast-3`)** dengan dual-domain **`beesa.duckdns.org`** & **`kopibaraa.duckdns.org`**.

> [!IMPORTANT]
> **Aturan Keamanan Kunci & Override Lokal:**
> - File `.pem` (`vm1-data-plane/produck_key.pem`, `vm2-app-plane/key-n8n-ec2.pem`) hanya disimpan di lokal dan **sudah diblokir** di `.gitignore` dan semua `.dockerignore` (jangan pernah upload ke VM atau sertakan ke image).
> - Jangan pernah menyalin `.env` lokal atau override sementara lokal (`docker-compose.local.yml`, `caddy/Caddyfile.local`) ke server cloud produksi.

---

## 0. Peta Port Lokal Bebas Bentrok & Alur Bertahap

Untuk menghindari bentrok dengan service lokal lain (mis. container existing di port `5678`, `3000`, `5690`, `8080`, `wasisten-waha`), pengujian lokal **wajib** memakai pemetaan berikut:

| Service | Port Host Lokal Aman | Port Container Internal | Catatan |
| :--- | :--- | :--- | :--- |
| **Beesa Control Center UI (Caddy Basic Auth)** | `127.0.0.1:8088` | `:80` | Akses Beesa Control Center (`opsadmin`, `Merchant: Kopibara`, 6 modul: Dashboard, AI Tanya Data & Suara, Pesanan & Stok, Pesan Pelanggan, Input Penjualan, Persetujuan Data + Bulk Approve) & same-origin `/api/*` + `/health/pipeline` |
| **Kopibara Storefront Publik (Caddy No-Auth)** | `127.0.0.1:8089` | `:8089` | **Pure Buyer Only**: Katalog 5 cabang × 12 produk (`/kopibara/*.webp`), Pesanan Saya, Chat Cabang, Keranjang *single-branch* & Checkout ACID, Saldo `Rp 2.500.000`, `Tanya Kafi` (hanya proxy `/api/v1/shop/*`) |
| **FastAPI** | `127.0.0.1:8000` | `:8000` | Akses langsung `/health/pipeline` & `/docs` (`ENABLE_DOCS=true` saat dev); seluruh endpoint `/api/v1/store/*` & `/api/v1/analytics/*` wajib `X-API-Key` |
| **n8n (SQLite)** | `127.0.0.1:5679` | `:5678` | Menghindari bentrok `:5678`/`:5690`; internal container tetap `5678` (`N8N_BASE_URL=http://n8n:5678`) |
| **WAHA (`vm2-waha`, `NOWEB`, `512m`)** | `127.0.0.1:3002` | `:3000` | Override lokal `!override` menghindari bentrok `:3000` (`wasisten-waha`); internal `app_net` tetap `http://waha:3000` (**khusus customer-facing**) |
| **Postgres Serving & Storefront (`produck`)** | `127.0.0.1:5432` | `:5432` | Hanya schema `mart` & `app` (termasuk 7 tabel `app.shop_*` `JSONB` + GIN index; ubah port host ke `5434` jika `5432` terpakai) |
| **Airflow UI (opsional VM 1 lokal)** | `127.0.0.1:8081` | `:8080` | Postgres metadata VM 1 (`airflow_meta`) **tidak** punya port host |
| **Uptime Kuma (opsional VM 1 lokal)** | `127.0.0.1:3001` | `:3001` | Hindari `3000`; atau pakai Uptime Kuma di Azure VM 1 |

Cek port lokal sebelum mulai:
```bash
ss -tlnp | grep -E ':(5432|8088|8089|8000|5679|3002|8081|3001)\b' || echo "Semua port aman"
```

---

## Fase A — Deploy VM 1 di Azure (`indonesiacentral`)

1. **Siapkan Azure NSG & OS:**
   - Azure NSG hanya membuka `22/tcp` (IP admin kamu). **Jangan buka `5432`, `8080`, atau `3001` ke publik.**
   - Sync folder proyek ke Azure tanpa ikut mengirim `.pem`:
     ```bash
     rsync -avz --exclude='.git' --exclude='*.pem' --exclude='*.key' --exclude='.env' \
       -e "ssh -i vm1-data-plane/produck_key.pem" \
       /home/bay/Documents/Hacktiv8/Milestones/AIEN-Capstone/ \
       azureuser@<VM1_PUBLIC_IP>:~/aien-capstone/
     ```
2. **Bootstrap & Tailscale di Azure VM 1:**
   ```bash
   sudo ./scripts/bootstrap-vm1-azure.sh
   sudo tailscale up
   tailscale ip -4   # catat <VM1_TAILSCALE_IP>, mis. 100.64.10.11
   ```
3. **Generate `.env` VM 1 & Start Stack:**
   ```bash
   ./scripts/generate-secrets.sh --write-env --vm1-only --domain beesa.duckdns.org --vm1-ip <VM1_TAILSCALE_IP>
   chmod 600 vm1-data-plane/.env
   cd vm1-data-plane && docker compose up -d --build
   sudo docker compose ps
   ```
   - `AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=True` menjaga jadwal `@hourly` tetap paused sampai VM 2 siap.
   - Uji reachability Tailscale: `curl -fsS http://<VM1_TAILSCALE_IP>:8080/health` dan `curl -IL http://<VM1_TAILSCALE_IP>:3001/`.

---

## Fase B — Build & Uji VM 2 Secara Lokal (Standalone / Hybrid Tailscale)

### Langkah B.1 — Generate `.env` VM 2 (Selaras dengan Pairing Secrets VM 1)
Jika VM 1 sudah deploy dengan `--vm1-only`, salin 3 nilai pairing secret dari Azure `vm1-data-plane/.env` (`VM2_DWH_DB_PASSWORD`, `AIRFLOW_WWW_USER_PASSWORD`, `N8N_WEBHOOK_SECRET`), atau generate `.env` lokal bersih untuk uji standalone:

```bash
./scripts/generate-secrets.sh \
  --write-env \
  --domain localhost \
  --shop-domain kopibaraa.duckdns.org \
  --vm1-ip <VM1_TAILSCALE_IP_ATAU_127.0.0.1> \
  --vm2-ip 127.0.0.1 \
  --ops-user opsadmin
```
> **Simpan plaintext `OPS_BASIC_AUTH_PASSWORD` & `WAHA_DASHBOARD_PASSWORD` dari output terminal!** Hanya bcrypt hash `$$`-escaped (`OPS_BASIC_AUTH_HASH`) yang masuk `.env`.

Sesuaikan baris berikut pada **`vm2-app-plane/.env`** untuk mode uji lokal HTTP (`localhost`):
```dotenv
DOMAIN=localhost
SHOP_DOMAIN=kopibaraa.duckdns.org
TZ=Asia/Jakarta

VM2_TAILSCALE_IP=127.0.0.1
POSTGRES_PORT=5432

# Kredensial pairing ke VM 1 Azure (bila uji hybrid lewat Tailscale):
VM1_TAILSCALE_IP=<VM1_TAILSCALE_IP>
AIRFLOW_API_URL=http://<VM1_TAILSCALE_IP>:8080/api/v1
# Samakan AIRFLOW_DB_PASSWORD, AIRFLOW_PASSWORD, N8N_WEBHOOK_SECRET dengan vm1-data-plane/.env Azure

# Lokal Beesa Control Center (:8088) & Kopibara Storefront (:8089)
CORS_ORIGINS=http://localhost:8088,http://localhost:8089
ENABLE_DOCS=true
WAHA_API_URL=http://waha:3000
N8N_DIVISION_NOTIFY_WEBHOOK_URL=http://n8n:5678/webhook/beesa-notify
```

### Langkah B.2 — Siapkan 2 File Override Lokal (`Caddyfile.local` & `docker-compose.local.yml`)

1. **`vm2-app-plane/caddy/Caddyfile.local`** (HTTP `:80` Beesa Control Center ber-`basic_auth` + `:8089` Kopibara Pure Buyer Storefront publik tanpa `basic_auth`):
   ```bash
   cat <<'EOF' > vm2-app-plane/caddy/Caddyfile.local
   {
   	auto_https off
   }

   # Beesa Omnichannel Control Center (Basic Auth protected)
   :80 {
   	basic_auth {
   		{$OPS_BASIC_AUTH_USER} {$OPS_BASIC_AUTH_HASH}
   	}

   	handle /api/* {
   		reverse_proxy fastapi:8000 {
   			header_up X-API-Key {$API_KEY}
   		}
   	}

   	handle /health/pipeline {
   		reverse_proxy fastapi:8000 {
   			header_up X-API-Key {$API_KEY}
   		}
   	}

   	handle {
   		root * /srv/frontend
   		header /assets/* Cache-Control "public, max-age=31536000, immutable"
   		try_files {path} /index.html
   		file_server
   	}
   }

   # Kopibara Roastery & Alat Seduh Public Storefront (Pure Buyer Storefront, NO Basic Auth — Catalog, Checkout, Chat, Tanya Kafi)
   :8089 {
   	handle /api/v1/shop/* {
   		reverse_proxy fastapi:8000
   	}

   	handle {
   		root * /srv/frontend
   		header /assets/* Cache-Control "public, max-age=31536000, immutable"
   		try_files {path} /index.html
   		file_server
   	}
   }
   EOF
   ```

2. **`vm2-app-plane/docker-compose.local.yml`** (memakai port bebas bentrok `8088`, `8089`, `8000`, `5679`, `3002`, `5432`):
   ```bash
   cat <<'EOF' > vm2-app-plane/docker-compose.local.yml
   services:
     postgres-data:
       ports: !override
         - "127.0.0.1:${POSTGRES_PORT:-5432}:5432"

     caddy:
       ports: !override
         - "127.0.0.1:8088:80"
         - "127.0.0.1:8089:8089"
       volumes:
         - ./caddy/Caddyfile.local:/etc/caddy/Caddyfile:ro

     fastapi:
       ports:
         - "127.0.0.1:8000:8000"
       environment:
         WAHA_API_URL: http://waha:3000

     n8n:
       ports:
         - "127.0.0.1:5679:5678"
       environment:
         N8N_PROTOCOL: http
         N8N_HOST: localhost
         N8N_EDITOR_BASE_URL: http://localhost:5679
         WEBHOOK_URL: http://localhost:5679/
         N8N_SECURE_COOKIE: "false"
         WAHA_API_URL: http://waha:3000

     waha:
       ports: !override
         - "127.0.0.1:3002:3000"
   EOF
   ```

### Langkah B.3 — Migrasi (Jika Volume Existing), Start & Verifikasi Stack VM 2 Lokal

Jika upgrade dari volume `postgres_data` lama, jalankan migrasi SQL idempoten lebih dulu secara berurutan agar schema `app.shop_*` & ID cabang kanonik `kopibara-*` selaras:
```bash
docker exec -i vm2-postgres-data psql -U postgres -d produck < vm2-app-plane/postgres/migrations/2026-12-13_add_shop_jsonb.sql
docker exec -i vm2-postgres-data psql -U postgres -d produck < vm2-app-plane/postgres/migrations/2026-12-13_rebrand_kopi_bara.sql
docker exec -i vm2-postgres-data psql -U postgres -d produck < vm2-app-plane/postgres/migrations/2026-12-13_clean_kopibara_ids.sql
```

Lalu build & jalankan 5 service stack VM 2 dengan `--remove-orphans`:
```bash
cd vm2-app-plane
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build --remove-orphans
docker compose -f docker-compose.yml -f docker-compose.local.yml ps
```

Pastikan kelima container (`vm2-postgres-data`, `vm2-fastapi`, `vm2-caddy`, `vm2-n8n`, `vm2-waha`) seluruhnya `Up (healthy)` (dan total memory steady VM 2 `= 2688m` / `2.688 MiB`), lalu verifikasi pemisahan fisik `produck` dan least-privilege:
```bash
# Schema HANYA boleh `app` dan `mart` (TIDAK ADA `raw` maupun `stg`), dan \dt app.* menampilkan 7 tabel app.shop_*
docker exec vm2-postgres-data psql -U postgres -d produck -c "\dn" -c "\dt app.*" -c "\dt mart.*"

# Verifikasi least-privilege role_readonly_mart: boleh mart.* & app.freshness, ditolak di app.audit_query, app.sales_submissions, & app.shop_*
set -a && source .env && set +a
PGPASSWORD="$READONLY_MART_DB_PASSWORD" docker exec -e PGPASSWORD vm2-postgres-data \
  psql -U role_readonly_mart -d produck -c "SELECT COUNT(*) FROM mart.gold_omzet_harian;"
PGPASSWORD="$READONLY_MART_DB_PASSWORD" docker exec -e PGPASSWORD vm2-postgres-data \
  psql -U role_readonly_mart -d produck -c "SELECT * FROM app.audit_query;" || echo "OK: akses audit_query ditolak"
PGPASSWORD="$READONLY_MART_DB_PASSWORD" docker exec -e PGPASSWORD vm2-postgres-data \
  psql -U role_readonly_mart -d produck -c "SELECT COUNT(*) FROM app.shop_orders;" || echo "OK: akses app.shop_orders ditolak"
```

Opsional — seed 2.412 baris historis `.draft/contoh/penjualan_raw.csv` (idempoten, menjaga ~15 baris kotor DQ) ke `app.sales_submissions` melalui jaringan container Compose (image `fastapi` sudah memiliki `asyncpg` dan langsung mengakses host internal `postgres-data:5432` via `DATABASE_URL` di `vm2-app-plane/.env`):
```bash
# Dari root repo (setelah stack vm2-app-plane berstatus healthy)
docker compose -f vm2-app-plane/docker-compose.yml run --rm --no-deps \
  -v "$(pwd)/scripts:/seed/scripts:ro" \
  -v "$(pwd)/.draft:/seed/.draft:ro" \
  fastapi python /seed/scripts/seed_penjualan_raw.py \
    --csv /seed/.draft/contoh/penjualan_raw.csv
```
*(Jika menjalankan langsung dari host, pastikan package `asyncpg` terpasang dan arahkan `--dsn` ke `127.0.0.1:5432` pada mode lokal atau `${VM2_TAILSCALE_IP}:5432` pada VM 2 produksi.)*

| Service Lokal | URL Lokal Aman | Verifikasi |
| :--- | :--- | :--- |
| **Beesa Control Center UI (Caddy Static + API Proxy)** | `http://127.0.0.1:8088` | Tanpa auth -> `401`; Basic Auth (`opsadmin`) -> `200` React SPA (`Merchant: Kopibara`, 6 modul sidebar) |
| **Kopibara Pure Buyer Storefront** | `http://127.0.0.1:8089` | Publik `200`: `/api/v1/shop/sellers` (5 cabang `kopibara-*`), `/api/v1/shop/products?kota=Surabaya` (12 SKUs + `Alat Seduh`), `/kopibara/*.webp`, `/api/v1/store/orders` jatuh ke SPA HTML (tidak membocorkan JSON) |
| **FastAPI Pipeline Health** | `http://127.0.0.1:8000/health/pipeline` | Fresh boot -> `503` JSON (`database: "connected"`); setelah ELT -> `200`; `/api/v1/store/orders` tanpa `X-API-Key` -> `401` |
| **FastAPI Swagger (Dev Only)** | `http://127.0.0.1:8000/docs` | Aktif selama `ENABLE_DOCS=true` |
| **n8n Editor & Webhooks** | `http://127.0.0.1:5679` | Buat 8 credentials (`postgres-data:5432/produck`, `GANTI-ID-PG-RO/RW`, `GANTI-ID-WAHA-APIKEY`, `GANTI-ID-GDRIVE` Custom Scopes `drive.readonly`) & aktifkan 13 workflows (import `wf_rag_search.json` sebelum `wf_tanya_data.json` & `wf_rag_ingest_gdrive.json`) |
| **WAHA (`vm2-waha`)** | `http://127.0.0.1:3002/ping` | Mengembalikan `200 {"message":"pong"}`; dashboard di `http://127.0.0.1:3002/dashboard` (`WAHA_DASHBOARD_USERNAME=beesa`) |

### Langkah B.4 — Uji Split `:8089`/`:8088`, RBAC, Anti-Duplikat `REJECTED`, & Hybrid Pipeline
1. **Uji Caddy + RBAC (`:8089` vs `:8088`) & Smoke Test Lokal:**
   ```bash
   ./scripts/smoke-test.sh --local --ops-user opsadmin --ops-pass '<OPS_BASIC_AUTH_PASSWORD>'
   ```
   Verifikasi manual tambahan bila diperlukan:
   ```bash
   curl -fsS http://127.0.0.1:8089/api/v1/shop/sellers | head -c 300
   curl -fsS "http://127.0.0.1:8089/api/v1/shop/products?kota=Surabaya" | head -c 300
   curl -s -o /dev/null -w "Direct FastAPI no API key: %{http_code}\n" http://127.0.0.1:8000/api/v1/store/orders
   curl -s -o /dev/null -w "No auth :8088: %{http_code}\n" http://127.0.0.1:8088/
   curl -s -o /dev/null -w "Regional /store/orders: %{http_code}\n" -u "opsadmin:<OPS_BASIC_AUTH_PASSWORD>" -H "X-User-Scope: regional" -H "X-Branch-Id: Surabaya" http://127.0.0.1:8088/api/v1/store/orders
   curl -s -u "opsadmin:<OPS_BASIC_AUTH_PASSWORD>" -H "X-User-Scope: supervisor" -H "X-Branch-Id: Surabaya" -w "\nHTTP %{http_code}\n" http://127.0.0.1:8088/api/v1/store/summary
   curl -s -u "opsadmin:<OPS_BASIC_AUTH_PASSWORD>" -H "X-User-Scope: executive" -H "X-Branch-Id: ALL" -w "\nHTTP %{http_code}\n" http://127.0.0.1:8088/api/v1/store/orders
   ```
2. **Uji Retensi `REJECTED` Anti-Duplikat (`app.sales_submissions`):**
   - Upload CSV atau input manual transaksi `TRX-TEST-01`, ubah status menjadi `REJECTED` di halaman **Persetujuan Data**.
   - Upload ulang payload identik -> terskip (`skipped_count`), **nol baris baru** & status tetap `REJECTED`.
   - Upload ulang `TRX-TEST-01` dengan `qty`/`harga_satuan` yang sudah diperbaiki -> baris existing di-**UPDATE *in-place*** menjadi `PENDING`.
3. *(Opsional Hybrid ke Azure VM 1)* Jika laptop terhubung Tailscale, isi `VM2_TAILSCALE_IP=<LAPTOP_TAILSCALE_IP>` & bind `postgres-data` ke Tailscale IP laptop, lalu unpause & trigger `dag_elt_sales_pipeline` di `http://<VM1_TAILSCALE_IP>:8080` dan verifikasi `mart.*` + `app.freshness` terisi di `produck`.
4. **Uji n8n Lokal (`http://127.0.0.1:5679`):**
   - Pastikan credential Postgres di UI n8n menggunakan host **`postgres-data`**, port **`5432`**, database **`produck`**.
   - Uji `POST http://127.0.0.1:5679/webhook/sales-demo-basi` tanpa header `X-Webhook-Secret` -> wajib ditolak (`401`/`403`).

### Langkah B.5 — Bersihkan Artefak Uji Lokal Sebelum Deploy Cloud AWS
```bash
cd /home/bay/Documents/Hacktiv8/Milestones/AIEN-Capstone
docker compose -f vm2-app-plane/docker-compose.yml -f vm2-app-plane/docker-compose.local.yml down -v
rm -f vm2-app-plane/.env vm2-app-plane/docker-compose.local.yml vm2-app-plane/caddy/Caddyfile.local
```

---

## Fase C — Deploy VM 2 ke AWS EC2 (`ap-southeast-3`)

1. **AWS Opt-In & Security Group:** Aktifkan region **`ap-southeast-3`**, pasang **Static Elastic IP**, buka di SG **hanya** `22/tcp` (IP admin), `80/tcp`, `443/tcp`, `443/udp`. **Jangan pernah buka `5432`, `8000`, `5678`, `3000`, atau `3001` ke publik.**
2. **DuckDNS Dual-Domain (`beesa.duckdns.org` & `kopibaraa.duckdns.org`):** Arahkan kedua domain ke Elastic IP VM 2 dan pastikan seluruh host resolve:
   ```bash
   dig +short beesa.duckdns.org app.beesa.duckdns.org api.beesa.duckdns.org n8n.beesa.duckdns.org status.beesa.duckdns.org airflow.beesa.duckdns.org kopibaraa.duckdns.org shop.kopibaraa.duckdns.org
   ```
3. **Sync Repo ke AWS VM 2 (tanpa `.pem` & tanpa `.env` lokal):**
   ```bash
   rsync -avz --exclude='.git' --exclude='*.pem' --exclude='*.key' --exclude='.env*' --exclude='*.local*' --exclude='node_modules' --exclude='__pycache__' \
     -e "ssh -i vm2-app-plane/key-n8n-ec2.pem" \
     /home/bay/Documents/Hacktiv8/Milestones/AIEN-Capstone/ \
     ubuntu@<VM2_ELASTIC_IP>:~/aien-capstone/
   ```
4. **Bootstrap AWS VM 2 & Tailscale:**
   ```bash
   ssh -i vm2-app-plane/key-n8n-ec2.pem ubuntu@<VM2_ELASTIC_IP>
   cd ~/aien-capstone
   sudo ./scripts/bootstrap-vm2-aws.sh --domain beesa.duckdns.org --shop-domain kopibaraa.duckdns.org --vm1-ip <VM1_TAILSCALE_IP>
   sudo tailscale up
   tailscale ip -4   # catat <VM2_TAILSCALE_IP>
   tailscale ping <VM1_TAILSCALE_IP>
   ```
5. **Siapkan `vm2-app-plane/.env` Produksi & Start Stack VM 2:**
   - Isi `DOMAIN=beesa.duckdns.org`, `SHOP_DOMAIN=kopibaraa.duckdns.org`, `ACME_EMAIL`, `VM1_TAILSCALE_IP`, `VM2_TAILSCALE_IP`, `DATABASE_URL` (`@postgres-data:5432/produck`), 3 pairing secret identik dengan Azure VM 1 (`AIRFLOW_DB_PASSWORD`, `AIRFLOW_PASSWORD`, `N8N_WEBHOOK_SECRET`), `OPS_BASIC_AUTH_HASH` (`$$`), `API_KEY`, `N8N_ENCRYPTION_KEY`, `WAHA_API_URL=http://waha:3000`, `WAHA_API_KEY`, `WAHA_DASHBOARD_USERNAME=beesa`, `WAHA_DASHBOARD_PASSWORD`, `N8N_DIVISION_NOTIFY_WEBHOOK_URL=http://n8n:5678/webhook/beesa-notify`, `GDRIVE_RAG_ROOT_FOLDER_ID` (folder root berisi `umum`/`operator`/`supervisor`/`regional`/`executive`), `TELEGRAM_ALERT_CHAT_ID`, `TELEGRAM_CHAT_ID_OPS/SALES/CS/FINANCE/EXECUTIVE`, `TELEGRAM_ALLOWED_CHAT_IDS`, dan `TELEGRAM_BOT_USERNAME`.
   ```bash
   cd ~/aien-capstone/vm2-app-plane
   chmod 600 .env
   docker compose up -d --build
   docker compose ps
   docker compose logs -f caddy
   ```
   - Pair WhatsApp WAHA QR melalui SSH tunnel aman (tanpa membuka port `3000` ke publik):
     ```bash
     ssh -i vm2-app-plane/key-n8n-ec2.pem -L 3000:127.0.0.1:3000 ubuntu@<VM2_ELASTIC_IP>
     # Lalu buka http://127.0.0.1:3000/dashboard di browser lokal untuk scan QR
     ```
6. **Hubungkan Azure VM 1 ke `<VM2_TAILSCALE_IP>` & Unpause DAG:**
   - Di Azure VM 1: isi `DOMAIN=beesa.duckdns.org`, `VM2_TAILSCALE_IP=<VM2_TAILSCALE_IP>`, `N8N_DQ_ALERT_URL=https://n8n.beesa.duckdns.org/webhook/pipeline-alert` di `vm1-data-plane/.env`, jalankan `docker compose up -d` untuk me-recreate container Airflow, lalu (opsional) kunci UFW VM 1 dengan `sudo ./scripts/bootstrap-vm1-azure.sh --vm2-ip <VM2_TAILSCALE_IP>`.
   - Buka `https://airflow.beesa.duckdns.org` (Basic Auth Caddy -> login Airflow), unpause `dag_elt_sales_pipeline` dan `dag_ad_hoc_csv_ingest`.
7. **Setup n8n (13 Workflows), Uptime Kuma Out-of-Band & Smoke Test:**
   - Di `https://n8n.beesa.duckdns.org`: buat 7 credentials (`GANTI-ID-PG-RO` & `GANTI-ID-PG-RW` menuju `postgres-data:5432/produck`, `GANTI-ID-OPENAI`, `GANTI-ID-TELEGRAM`, `GANTI-ID-GDRIVE` tipe `googleDriveOAuth2Api` dengan **Custom Scopes** `https://www.googleapis.com/auth/drive.readonly`, `GANTI-ID-WEBHOOK-SECRET`, `GANTI-ID-WAHA-APIKEY`), import `wf_n8n_error_handler.json`, `wf_mcp_server.json` & `wf_rag_search.json` lebih dulu lalu tautkan `GANTI-ID-WF-ERROR-HANDLER` (pada `settings.errorWorkflow` ke-12 workflow operasional) & `GANTI-ID-WF-RAG-SEARCH` (di `wf_tanya_data.json`), lanjut import & aktifkan `wf_rag_ingest_gdrive.json` (`Schedule 7 hari`) serta seluruh workflow lainnya, lalu uji sync manual RAG:
     ```bash
     curl -fsS -X POST "https://n8n.beesa.duckdns.org/webhook/rag-sync-gdrive" -H "X-Webhook-Secret: <N8N_WEBHOOK_SECRET>" -H "Content-Type: application/json" -d '{"force_reindex":true}'
     ```
   - Di `https://status.beesa.duckdns.org` (Uptime Kuma di VM 1): pasang notifikasi **Telegram Bot out-of-band langsung ke grup Ops** + monitor HTTPS (`*.beesa.duckdns.org`, `kopibaraa.duckdns.org`) & TCP `<VM2_TAILSCALE_IP>:5432`.
   - Jalankan smoke test akhir:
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

---

## Troubleshooting Cepat

| Masalah | Penyebab Umum | Solusi Cepat |
| :--- | :--- | :--- |
| **`Basic Auth` di `app.`/`airflow.` menolak atau Airflow `/api/v1` error** | `$` bcrypt tidak di-escape menjadi `$$`, atau Caddy meneruskan header `Authorization` ke Airflow | Pakai format `$$2a$$...` dari `generate-secrets.sh`, pastikan `ENABLE_PROXY_FIX=True` di VM 1 & `header_up -Authorization` di `airflow.` Caddyfile |
| **`/health/pipeline` mengembalikan `503`** | Fresh boot sebelum ada transaksi `APPROVED` dipublish dari VM 1, lewat SLA 24h, atau `dq_status = 'gagal'` | Approve transaksi di Control Center, pastikan VM 1 DAG terhubung ke `<VM2_TAILSCALE_IP>:5432/produck`, jalankan `dag_elt_sales_pipeline` |
| **Login n8n di `http://127.0.0.1:5679` minta HTTPS** | `N8N_SECURE_COOKIE=true` masih aktif saat uji HTTP lokal | Pastikan VM 2 lokal dijalankan memakai `-f docker-compose.yml -f docker-compose.local.yml` |
| **WAHA lokal bentrok di port `:3000`** | `docker-compose.local.yml` belum memetakan `!override 127.0.0.1:3002:3000` | Jalankan dengan `-f docker-compose.yml -f docker-compose.local.yml`; container `fastapi`/`n8n` tetap memanggil `http://waha:3000` |
| **Container gagal bind Tailscale IP setelah VM reboot** | `dockerd` start sebelum `tailscale0` siap | Pastikan `/etc/systemd/system/docker.service.d/tailscale.conf` ada (dibuat oleh `bootstrap-vm1-azure.sh` & `bootstrap-vm2-aws.sh`) |
