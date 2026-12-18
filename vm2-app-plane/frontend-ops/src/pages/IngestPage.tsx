import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  FileSpreadsheet,
  Info,
  Lock,
  Send,
  ShieldAlert,
  Upload,
  X,
} from 'lucide-react';
import {
  canIngest,
  formatIDR,
  ingestCsv,
  ingestTransaction,
  KOPI_BARA_PRODUCT_PRESETS,
  ScopeContext,
} from '../services/api';

interface IngestPageProps {
  scopeContext: ScopeContext;
}

interface ToastState {
  type: 'success' | 'error';
  message: string;
}

const CITIES = ['Jakarta', 'Bandung', 'Surabaya', 'Medan', 'Makassar'] as const;

const CHANNEL_OPTIONS = [
  { value: 'web', label: 'Toko Online (Web)' },
  { value: 'toko', label: 'Toko Offline / Kedai' },
  { value: 'marketplace', label: 'Marketplace' },
  { value: 'WhatsApp', label: 'WhatsApp' },
  { value: 'POS', label: 'Kasir (POS)' },
] as const;

export const IngestPage: React.FC<IngestPageProps> = ({ scopeContext }) => {
  const today = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Jakarta',
  }).format(new Date());

  const isAllowedToIngest = canIngest(scopeContext.scope);
  const isBranchLocked =
    (scopeContext.scope === 'operator' || scopeContext.scope === 'supervisor') &&
    scopeContext.branchId !== 'ALL';

  const [trxId, setTrxId] = useState('');
  const [tanggal, setTanggal] = useState(today);
  const [kota, setKota] = useState(isBranchLocked ? scopeContext.branchId : 'Jakarta');
  const [selectedPreset, setSelectedPreset] = useState('');
  const [produk, setProduk] = useState('');
  const [qty, setQty] = useState<string>('1');
  const [hargaSatuan, setHargaSatuan] = useState<string>('');
  const [kanal, setKanal] = useState('web');

  const [submitting, setSubmitting] = useState(false);
  const [batchFile, setBatchFile] = useState<File | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploadingBatch, setUploadingBatch] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);
  const [infoOpen, setInfoOpen] = useState(false);
  const infoRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!infoOpen) return;
    const handleOutside = (event: MouseEvent) => {
      if (infoRef.current && !infoRef.current.contains(event.target as Node)) {
        setInfoOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setInfoOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [infoOpen]);

  useEffect(() => {
    if (isBranchLocked) {
      setKota(scopeContext.branchId);
    }
  }, [isBranchLocked, scopeContext.branchId]);

  const parsedQty = Number(qty);
  const parsedPrice = Number(hargaSatuan);
  const previewOmzet =
    Number.isFinite(parsedQty) &&
    Number.isFinite(parsedPrice) &&
    parsedQty > 0 &&
    parsedPrice > 0
      ? parsedQty * parsedPrice
      : 0;

  const validateManualForm = (): string | null => {
    if (!isAllowedToIngest) {
      return 'Peran Analis Regional hanya memiliki izin baca pada ringkasan bisnis.';
    }
    if (!tanggal) return 'Tanggal transaksi wajib diisi.';
    if (!kota.trim()) return 'Kota cabang wajib dipilih.';
    if (!produk.trim()) return 'Nama produk wajib diisi.';
    if (!Number.isInteger(parsedQty) || parsedQty <= 0) {
      return 'Qty harus berupa bilangan bulat lebih dari 0.';
    }
    if (!Number.isFinite(parsedPrice) || parsedPrice <= 0) {
      return 'Harga satuan harus lebih dari 0.';
    }
    if (!kanal.trim()) return 'Kanal penjualan wajib dipilih.';
    return null;
  };

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setToast(null);

    const validationError = validateManualForm();
    if (validationError) {
      setToast({ type: 'error', message: validationError });
      return;
    }

    setSubmitting(true);
    try {
      const res = await ingestTransaction(
        {
          trx_id: trxId.trim() || undefined,
          tanggal,
          kota: isBranchLocked ? scopeContext.branchId : kota.trim(),
          produk: produk.trim(),
          qty: parsedQty,
          harga_satuan: parsedPrice,
          kanal,
        },
        scopeContext
      );

      setToast({
        type: 'success',
        message:
          res.message ||
          `Transaksi ${res.trx_id || ''} berhasil dikirim ke antrean Persetujuan Data.`,
      });
      setTrxId('');
      setSelectedPreset('');
      setProduk('');
      setQty('1');
      setHargaSatuan('');
    } catch (err) {
      setToast({
        type: 'error',
        message:
          err instanceof Error
            ? err.message
            : 'Gagal mencatat transaksi manual.',
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] ?? null;
    if (file && !file.name.toLowerCase().endsWith('.csv')) {
      setToast({
        type: 'error',
        message: 'Format berkas tidak sesuai. Gunakan berkas daftar penjualan (.csv).',
      });
      e.target.value = '';
      return;
    }
    setBatchFile(file);
  };

  const handleBatchUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    setToast(null);

    if (!isAllowedToIngest) {
      setToast({
        type: 'error',
        message: 'Peran Analis Regional hanya memiliki izin baca pada ringkasan bisnis.',
      });
      return;
    }

    if (!batchFile) {
      setToast({
        type: 'error',
        message: 'Pilih berkas daftar penjualan terlebih dahulu.',
      });
      return;
    }

    setUploadingBatch(true);
    try {
      const res = await ingestCsv(batchFile, scopeContext);
      const countText =
        res.inserted_count !== undefined
          ? `${res.inserted_count} baris tercatat`
          : 'Berkas penjualan berhasil diproses';
      const skippedText =
        res.skipped_count && res.skipped_count > 0
          ? `, ${res.skipped_count} baris dilewati`
          : '';
      setToast({
        type: 'success',
        message:
          res.message ||
          `${countText}${skippedText} ke antrean Persetujuan Data (Referensi: ${res.batch_id || '-'}).`,
      });
      setBatchFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    } catch (err) {
      setToast({
        type: 'error',
        message:
          err instanceof Error ? err.message : 'Gagal mengunggah berkas penjualan.',
      });
    } finally {
      setUploadingBatch(false);
    }
  };

  return (
    <div className="space-y-6">
      <div ref={infoRef} className="relative inline-flex items-center gap-2">
        <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[26px]">
          Input Penjualan
        </h1>
        <button
          type="button"
          onClick={() => setInfoOpen((prev) => !prev)}
          aria-expanded={infoOpen}
          aria-label="Informasi Input Penjualan"
          title="Informasi halaman"
          className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full transition ${
            infoOpen
              ? 'bg-beesa-amber-soft text-beesa-amber-hover'
              : 'text-beesa-muted hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover'
          }`}
        >
          <Info className="h-[18px] w-[18px]" strokeWidth={1.8} />
        </button>

        {infoOpen && (
          <div
            role="dialog"
            aria-label="Keterangan Input Penjualan"
            className="absolute left-0 top-full z-30 mt-2 w-96 max-w-[calc(100vw-2rem)] rounded-[2px] border border-beesa-amber/40 bg-beesa-surface px-3.5 py-2.5 text-xs leading-relaxed text-beesa-muted shadow-md"
          >
            Catat transaksi harian cabang lintas kanal atau unggah rekap penjualan sekaligus. Semua catatan masuk menunggu konfirmasi sebelum diperhitungkan di{' '}
            <strong className="text-beesa-ink">Ringkasan Bisnis</strong>.
          </div>
        )}
      </div>

      {!isAllowedToIngest && (
        <div
          role="status"
          className="flex items-start gap-3 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft p-5 text-xs text-beesa-ink"
        >
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-beesa-amber" strokeWidth={1.6} />
          <div>
            <p className="font-semibold text-beesa-ink">Akses Baca Saja untuk Analis Regional</p>
            <p className="mt-1 leading-relaxed text-beesa-muted">
              Peran Analis Regional difokuskan memantau laporan pada menu{' '}
              <strong className="text-beesa-ink">Ringkasan Bisnis</strong>. Beralih ke peran{' '}
              <strong className="text-beesa-ink">Operator</strong>, <strong className="text-beesa-ink">Supervisor</strong>, atau{' '}
              <strong className="text-beesa-ink">Eksekutif</strong> untuk mencatat transaksi cabang.
            </p>
          </div>
        </div>
      )}

      {toast && (
        <div
          role="alert"
          className={`flex items-start justify-between rounded-[2px] border px-4 py-3 text-xs ${
            toast.type === 'success'
              ? 'border-beesa-ok/35 bg-beesa-ok-soft text-beesa-ok'
              : 'border-rose-300 bg-rose-50 text-rose-800'
          }`}
        >
          <div className="flex items-center gap-2">
            {toast.type === 'success' ? (
              <CheckCircle2 className="h-4 w-4 shrink-0" strokeWidth={1.6} />
            ) : (
              <AlertCircle className="h-4 w-4 shrink-0" strokeWidth={1.6} />
            )}
            <span>{toast.message}</span>
          </div>
          <button
            type="button"
            onClick={() => setToast(null)}
            className="ml-4 text-current opacity-70 hover:opacity-100"
            aria-label="Tutup notifikasi"
          >
            <X className="h-4 w-4" strokeWidth={1.6} />
          </button>
        </div>
      )}

      <div
        className={`grid grid-cols-1 gap-6 lg:grid-cols-3 ${
          !isAllowedToIngest ? 'pointer-events-none opacity-60' : ''
        }`}
      >
        {/* Manual Entry Form */}
        <div className="rounded-[2px] border border-beesa-border bg-beesa-surface p-6 lg:col-span-2">
          <h3 className="text-[18px] font-semibold tracking-tight text-beesa-ink">
            Catat Transaksi Manual
          </h3>
          <p className="mt-1 text-xs text-beesa-muted">
            Validasi harga dan jumlah diterapkan otomatis sebelum masuk ke daftar persetujuan.
          </p>

          <form onSubmit={handleManualSubmit} className="mt-5 space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="trx_id"
                  className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
                >
                  Nomor Referensi (opsional)
                </label>
                <input
                  id="trx_id"
                  type="text"
                  disabled={!isAllowedToIngest}
                  value={trxId}
                  onChange={(e) => setTrxId(e.target.value)}
                  placeholder="Otomatis dibuat jika kosong"
                  className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:opacity-60"
                />
              </div>

              <div>
                <label
                  htmlFor="tanggal"
                  className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
                >
                  Tanggal *
                </label>
                <input
                  id="tanggal"
                  type="date"
                  required
                  disabled={!isAllowedToIngest}
                  value={tanggal}
                  onChange={(e) => setTanggal(e.target.value)}
                  className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:opacity-60"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="kota"
                  className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
                >
                  <span>Kota Cabang *</span>
                  {isBranchLocked && (
                    <span className="inline-flex items-center gap-1 text-[10px] font-normal normal-case text-beesa-amber">
                      <Lock className="h-3 w-3" strokeWidth={1.6} />
                      Cabang aktif
                    </span>
                  )}
                </label>
                <select
                  id="kota"
                  disabled={!isAllowedToIngest || isBranchLocked}
                  value={kota}
                  onChange={(e) => setKota(e.target.value)}
                  className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:opacity-60"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="kanal"
                  className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
                >
                  Kanal Penjualan *
                </label>
                <select
                  id="kanal"
                  disabled={!isAllowedToIngest}
                  value={kanal}
                  onChange={(e) => setKanal(e.target.value)}
                  className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:opacity-60"
                >
                  {CHANNEL_OPTIONS.map((ch) => (
                    <option key={ch.value} value={ch.value}>
                      {ch.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label
                htmlFor="preset-sku"
                className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
              >
                Pilih Cepat 12 Sajian Kopibara (opsional)
              </label>
              <select
                id="preset-sku"
                disabled={!isAllowedToIngest}
                value={selectedPreset}
                onChange={(e) => {
                  const code = e.target.value;
                  setSelectedPreset(code);
                  const found = KOPI_BARA_PRODUCT_PRESETS.find((p) => p.code === code);
                  if (found) {
                    setProduk(found.name);
                    setHargaSatuan(String(found.price));
                  }
                }}
                className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:opacity-60"
              >
                <option value="">-- Pilih dari 12 Produk Kopibara (atau isi manual) --</option>
                <optgroup label="8 Menu Utama">
                  {KOPI_BARA_PRODUCT_PRESETS.filter((p) => p.isCore).map((p) => (
                    <option key={p.code} value={p.code}>
                      {p.name} &mdash; {formatIDR(p.price)}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="4 Alat Seduh">
                  {KOPI_BARA_PRODUCT_PRESETS.filter((p) => !p.isCore).map((p) => (
                    <option key={p.code} value={p.code}>
                      {p.name} &mdash; {formatIDR(p.price)}
                    </option>
                  ))}
                </optgroup>
              </select>
            </div>

            <div>
              <label
                htmlFor="produk"
                className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
              >
                Produk *
              </label>
              <input
                id="produk"
                type="text"
                required
                disabled={!isAllowedToIngest}
                value={produk}
                onChange={(e) => {
                  setProduk(e.target.value);
                  setSelectedPreset('');
                }}
                placeholder="Contoh: Kopi Arabika 250g"
                className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:opacity-60"
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="qty"
                  className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
                >
                  Jumlah (Unit) *
                </label>
                <input
                  id="qty"
                  type="number"
                  min={1}
                  step={1}
                  required
                  disabled={!isAllowedToIngest}
                  value={qty}
                  onChange={(e) => setQty(e.target.value)}
                  className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink tabular-nums focus:border-beesa-amber focus:outline-none disabled:opacity-60"
                />
              </div>

              <div>
                <label
                  htmlFor="harga_satuan"
                  className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-beesa-muted"
                >
                  Harga Satuan (IDR) *
                </label>
                <input
                  id="harga_satuan"
                  type="number"
                  min={1}
                  step="any"
                  required
                  disabled={!isAllowedToIngest}
                  value={hargaSatuan}
                  onChange={(e) => setHargaSatuan(e.target.value)}
                  placeholder="Contoh: 85000"
                  className="mt-1 w-full rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3 py-2 text-xs text-beesa-ink tabular-nums focus:border-beesa-amber focus:outline-none disabled:opacity-60"
                />
              </div>
            </div>

            <div className="flex items-center justify-between rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-4 py-3 text-xs">
              <span className="font-medium text-beesa-muted">Estimasi Nilai Penjualan</span>
              <span className="font-bold text-beesa-ink tabular-nums">
                {formatIDR(previewOmzet)}
              </span>
            </div>

            <div className="pt-1">
              <button
                type="submit"
                disabled={!isAllowedToIngest || submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-[2px] bg-beesa-amber px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-beesa-amber-hover disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
              >
                <Send className="h-3.5 w-3.5" strokeWidth={1.6} />
                <span>{submitting ? 'Menyimpan...' : 'Kirim Catatan Penjualan'}</span>
              </button>
            </div>
          </form>
        </div>

        {/* Batch File Upload */}
        <div className="rounded-[2px] border border-beesa-border bg-beesa-surface p-6">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="h-5 w-5 text-beesa-amber" strokeWidth={1.6} />
            <h3 className="text-[18px] font-semibold tracking-tight text-beesa-ink">
              Unggah Berkas Penjualan
            </h3>
          </div>
          <p className="mt-1 text-xs text-beesa-muted">
            Unggah banyak catatan transaksi sekaligus ke daftar persetujuan cabang.
          </p>

          <form onSubmit={handleBatchUpload} className="mt-5 space-y-4">
            <label
              htmlFor="batch-upload"
              className="flex cursor-pointer flex-col items-center justify-center rounded-[2px] border border-dashed border-beesa-border bg-beesa-surface-alt p-6 text-center transition hover:border-beesa-amber hover:bg-beesa-amber-soft/30"
            >
              <Upload className="h-7 w-7 text-beesa-muted" strokeWidth={1.5} />
              <span className="mt-2 text-xs font-semibold text-beesa-ink">
                {batchFile ? batchFile.name : 'Pilih berkas tabel (.csv)'}
              </span>
              <span className="mt-1 text-[11px] text-beesa-muted">
                {batchFile ? `${(batchFile.size / 1024).toFixed(1)} KB` : 'Maksimal 10 MB'}
              </span>
              <input
                ref={fileInputRef}
                id="batch-upload"
                type="file"
                accept=".csv,text/csv"
                disabled={!isAllowedToIngest}
                onChange={handleFileChange}
                className="hidden"
              />
            </label>

            <div className="rounded-[2px] border border-beesa-border bg-beesa-surface-alt p-3 text-xs text-beesa-muted">
              <p className="font-semibold text-beesa-ink">Urutan Kolom Berkas:</p>
              <code className="mt-1 block break-all rounded-[2px] border border-beesa-border bg-beesa-surface p-1.5 font-mono text-[11px] text-beesa-ink">
                trx_id,tanggal,kota,produk,qty,harga_satuan,kanal
              </code>
              {isBranchLocked && (
                <p className="mt-2 text-[11px] text-beesa-amber-hover">
                  Cabang aktif: pastikan kolom kota sesuai dengan cabang{' '}
                  <strong>{scopeContext.branchId}</strong>.
                </p>
              )}
            </div>

            <button
              type="submit"
              disabled={!isAllowedToIngest || uploadingBatch || !batchFile}
              className="inline-flex w-full items-center justify-center gap-2 rounded-[2px] bg-beesa-slate-deep px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-beesa-slate disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5" strokeWidth={1.6} />
              <span>{uploadingBatch ? 'Mengunggah...' : 'Unggah Berkas Penjualan'}</span>
            </button>
          </form>
        </div>
      </div>
    </div>
  );
};
