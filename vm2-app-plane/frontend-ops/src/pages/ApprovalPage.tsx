import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Info,
  RefreshCw,
  ShieldAlert,
  X,
} from 'lucide-react';
import {
  ApprovalRecord,
  ApprovalStatus,
  bulkUpdateApprovalStatus,
  canApprove,
  canBulkApprove,
  canViewApprovals,
  formatIDR,
  getApprovals,
  ScopeContext,
  updateApprovalStatus,
} from '../services/api';

interface ApprovalPageProps {
  scopeContext: ScopeContext;
}

const PAGE_SIZE = 50;

const TABS: { label: string; value: ApprovalStatus }[] = [
  { label: 'Menunggu', value: 'PENDING' },
  { label: 'Disetujui', value: 'APPROVED' },
  { label: 'Ditolak', value: 'REJECTED' },
];

function StatusBadge({ status }: { status: ApprovalStatus }) {
  if (status === 'APPROVED') {
    return (
      <span className="inline-flex items-center gap-1 rounded-[2px] bg-beesa-ok-soft px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-[0.04em] text-beesa-ok">
        <CheckCircle2 className="h-3 w-3" strokeWidth={1.7} />
        Disetujui
      </span>
    );
  }
  if (status === 'REJECTED') {
    return (
      <span className="inline-flex items-center gap-1 rounded-[2px] bg-rose-50 px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-[0.04em] text-rose-800">
        <X className="h-3 w-3" strokeWidth={1.7} />
        Ditolak
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-[2px] bg-beesa-amber-soft px-2 py-0.5 text-[10.5px] font-bold uppercase tracking-[0.04em] text-beesa-amber-hover">
      <Clock className="h-3 w-3" strokeWidth={1.7} />
      Menunggu
    </span>
  );
}

export const ApprovalPage: React.FC<ApprovalPageProps> = ({ scopeContext }) => {
  const allowedToView = canViewApprovals(scopeContext.scope);
  const allowedToApprove = canApprove(scopeContext.scope);
  const allowedToBulkApprove = canBulkApprove(scopeContext.scope);

  const [activeTab, setActiveTab] = useState<ApprovalStatus>('PENDING');
  const [offset, setOffset] = useState(0);
  const [records, setRecords] = useState<ApprovalRecord[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  const [loading, setLoading] = useState(false);
  const [actionId, setActionId] = useState<number | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [conflictWarning, setConflictWarning] = useState<string | null>(null);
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

  const scopeKey = `${scopeContext.scope}:${scopeContext.branchId}`;
  const lastScopeKeyRef = useRef<string>(scopeKey);
  const requestSeqRef = useRef<number>(0);

  const approverLabel =
    scopeContext.email ||
    (scopeContext.scope === 'executive'
      ? 'executive-approver'
      : `supervisor-${scopeContext.branchId.toLowerCase()}`);

  const loadApprovals = useCallback(async () => {
    const reqId = ++requestSeqRef.current;

    if (!allowedToView) {
      setRecords([]);
      setTotalCount(0);
      setSelectedIds([]);
      setError(null);
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const result = await getApprovals(activeTab, scopeContext, {
        limit: PAGE_SIZE,
        offset,
      });
      if (reqId !== requestSeqRef.current) return;

      if (result.total === 0 && offset > 0) {
        setOffset(0);
        return;
      }
      if (result.items.length === 0 && result.total > 0 && offset > 0) {
        const lastPageOffset = Math.max(
          0,
          Math.floor((result.total - 1) / PAGE_SIZE) * PAGE_SIZE
        );
        if (lastPageOffset !== offset) {
          setOffset(lastPageOffset);
          return;
        }
      }
      setRecords(result.items);
      setTotalCount(result.total);
      setSelectedIds([]);
    } catch (err) {
      if (reqId !== requestSeqRef.current) return;
      setError(
        err instanceof Error ? err.message : 'Gagal memuat daftar persetujuan data.'
      );
      setRecords([]);
      setTotalCount(0);
      setSelectedIds([]);
    } finally {
      if (reqId === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, [activeTab, allowedToView, offset, scopeContext]);

  useEffect(() => {
    if (lastScopeKeyRef.current !== scopeKey) {
      lastScopeKeyRef.current = scopeKey;
      requestSeqRef.current += 1;
      setSelectedIds([]);
      if (offset !== 0) {
        setOffset(0);
        return;
      }
    }
    void loadApprovals();
  }, [loadApprovals, offset, scopeKey]);

  const handleDecision = async (
    id: number,
    decision: 'APPROVED' | 'REJECTED'
  ) => {
    if (!allowedToApprove) return;

    setActionId(id);
    setError(null);
    setFeedback(null);
    setConflictWarning(null);

    try {
      await updateApprovalStatus(id, decision, approverLabel, scopeContext);
      setFeedback(
        `Catatan penjualan #${id} berhasil ${
          decision === 'APPROVED' ? 'disetujui' : 'ditolak'
        }.`
      );
      setSelectedIds((prev) => prev.filter((item) => item !== id));
      await loadApprovals();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : `Gagal memperbarui status transaksi #${id}.`
      );
    } finally {
      setActionId(null);
    }
  };

  const handleBulkDecision = async (
    decision: 'APPROVED' | 'REJECTED',
    applyToAllPending: boolean
  ) => {
    if (!allowedToBulkApprove || bulkBusy) return;
    if (!applyToAllPending && selectedIds.length === 0) return;

    setBulkBusy(true);
    setError(null);
    setFeedback(null);
    setConflictWarning(null);

    try {
      const res = await bulkUpdateApprovalStatus(scopeContext, {
        approval_status: decision,
        approved_by: approverLabel,
        record_ids: applyToAllPending ? undefined : selectedIds,
        apply_to_all_pending: applyToAllPending,
      });

      setFeedback(
        res.message ||
          `${res.updated_count} transaksi berhasil ${
            decision === 'APPROVED' ? 'disetujui' : 'ditolak'
          }.`
      );
      if (res.skipped_conflict_count > 0) {
        setConflictWarning(
          `${res.skipped_conflict_count} transaksi dilewati karena bentrok dengan catatan yang sudah pernah ditolak.`
        );
      }
      setSelectedIds([]);
      await loadApprovals();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Gagal memproses persetujuan massal.'
      );
    } finally {
      setBulkBusy(false);
    }
  };

  if (!allowedToView) {
    return (
      <div className="space-y-6">
        <div ref={infoRef} className="relative inline-flex items-center gap-2">
          <h1 className="text-[22px] font-semibold tracking-tight text-beesa-ink sm:text-[26px]">
            Persetujuan Data Penjualan
          </h1>
          <button
            type="button"
            onClick={() => setInfoOpen((prev) => !prev)}
            aria-expanded={infoOpen}
            aria-label="Informasi Persetujuan Data Penjualan"
            title="Informasi halaman"
            className={`inline-flex h-7 w-7 items-center justify-center rounded-full transition ${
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
              aria-label="Keterangan Persetujuan Data Penjualan"
              className="absolute left-0 top-full z-30 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-[2px] border border-beesa-amber/40 bg-beesa-surface px-3.5 py-2.5 text-xs leading-relaxed text-beesa-muted shadow-md"
            >
              Verifikasi catatan penjualan cabang sebelum masuk ke{' '}
              <strong className="text-beesa-ink">Ringkasan Bisnis</strong>.
            </div>
          )}
        </div>

        <div
          role="status"
          className="flex items-start gap-3 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft p-5 text-xs text-beesa-ink"
        >
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-beesa-amber" strokeWidth={1.6} />
          <div>
            <p className="font-semibold text-beesa-ink">Akses Terbatas untuk Analis Regional</p>
            <p className="mt-1 leading-relaxed text-beesa-muted">
              Peran Analis Regional tidak memproses persetujuan penjualan. Gunakan menu{' '}
              <strong className="text-beesa-ink">Ringkasan Bisnis</strong> untuk memantau kinerja cabang{' '}
              <strong className="text-beesa-ink">{scopeContext.branchId}</strong>.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const showActionColumn = activeTab === 'PENDING' && allowedToApprove;
  const showBulkSelection = activeTab === 'PENDING' && allowedToBulkApprove;
  const visibleIds = records.map((r) => r.id);
  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedIds.includes(id));

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(visibleIds);
    }
  };

  const toggleSelectRow = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const startItem = totalCount === 0 ? 0 : offset + 1;
  const endItem = Math.min(offset + records.length, totalCount);
  const totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
  const currentPage =
    totalCount === 0
      ? 1
      : Math.min(totalPages, Math.floor(offset / PAGE_SIZE) + 1);
  const hasPrev = offset > 0;
  const hasNext = offset + PAGE_SIZE < totalCount;

  const colSpan = 9 + (showActionColumn ? 1 : 0) + (showBulkSelection ? 1 : 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div ref={infoRef} className="relative flex items-center gap-2">
          <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[26px]">
            Persetujuan Data Penjualan
          </h1>
          <button
            type="button"
            onClick={() => setInfoOpen((prev) => !prev)}
            aria-expanded={infoOpen}
            aria-label="Informasi Persetujuan Data Penjualan"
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
              aria-label="Keterangan Persetujuan Data Penjualan"
              className="absolute left-0 top-full z-30 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-[2px] border border-beesa-amber/40 bg-beesa-surface px-3.5 py-2.5 text-xs leading-relaxed text-beesa-muted shadow-md"
            >
              Tinjau catatan penjualan manual maupun berkas sebelum masuk ke{' '}
              <strong className="text-beesa-ink">Ringkasan Bisnis</strong>.
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={() => void loadApprovals()}
          disabled={loading || bulkBusy}
          title="Muat Ulang"
          aria-label="Muat Ulang"
          className="inline-flex h-8 w-8 items-center justify-center self-start rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-50 sm:self-auto"
        >
          <RefreshCw
            className={`h-[18px] w-[18px] ${loading ? 'animate-spin' : ''}`}
            strokeWidth={1.8}
          />
        </button>
      </div>

      {!allowedToApprove && (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-4 py-3 text-xs text-beesa-ink"
        >
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.6} />
          <span>
            Mode Baca Saja untuk cabang{' '}
            <strong className="text-beesa-ink">{scopeContext.branchId}</strong>: keputusan menyetujui atau menolak catatan penjualan hanya tersedia bagi{' '}
            <strong className="text-beesa-ink">Supervisor</strong> dan{' '}
            <strong className="text-beesa-ink">Eksekutif</strong>.
          </span>
        </div>
      )}

      {/* Filter Tabs */}
      <div className="border-b border-beesa-border">
        <nav className="-mb-px flex space-x-6" aria-label="Status persetujuan">
          {TABS.map((tab) => {
            const isActive = activeTab === tab.value;
            return (
              <button
                key={tab.value}
                type="button"
                onClick={() => {
                  if (activeTab === tab.value) return;
                  requestSeqRef.current += 1;
                  setFeedback(null);
                  setConflictWarning(null);
                  setSelectedIds([]);
                  setOffset(0);
                  setActiveTab(tab.value);
                }}
                className={`whitespace-nowrap border-b-2 px-1 py-3 text-xs font-semibold transition ${
                  isActive
                    ? 'border-beesa-amber text-beesa-ink'
                    : 'border-transparent text-beesa-muted hover:text-beesa-ink'
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Bulk Approve Toolbar */}
      {showBulkSelection && (
        <div className="flex flex-col gap-3 rounded-[2px] border border-beesa-border bg-beesa-surface p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="text-xs text-beesa-ink">
            <span className="font-semibold text-beesa-ink">Tindakan Massal:</span>{' '}
            {selectedIds.length > 0
              ? `${selectedIds.length} catatan terpilih di halaman ini`
              : 'Centang baris atau setujui seluruh catatan menunggu di cabang aktif.'}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={bulkBusy || selectedIds.length === 0}
              onClick={() => void handleBulkDecision('APPROVED', false)}
              className="inline-flex items-center gap-1.5 rounded-[2px] bg-beesa-ok px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Check className="h-3.5 w-3.5" strokeWidth={1.7} />
              <span>Setujui Terpilih ({selectedIds.length})</span>
            </button>

            <button
              type="button"
              disabled={bulkBusy || selectedIds.length === 0}
              onClick={() => void handleBulkDecision('REJECTED', false)}
              className="inline-flex items-center gap-1.5 rounded-[2px] bg-rose-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-800 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <X className="h-3.5 w-3.5" strokeWidth={1.7} />
              <span>Tolak Terpilih ({selectedIds.length})</span>
            </button>

            <button
              type="button"
              disabled={bulkBusy || totalCount === 0}
              onClick={() => void handleBulkDecision('APPROVED', true)}
              className="inline-flex items-center gap-1.5 rounded-[2px] bg-beesa-slate-deep px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-beesa-slate disabled:cursor-not-allowed disabled:opacity-45"
            >
              <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.7} />
              <span>
                {scopeContext.scope === 'executive'
                  ? 'Setujui Semua Menunggu (Semua Cabang)'
                  : `Setujui Semua Menunggu (${scopeContext.branchId})`}
              </span>
            </button>
          </div>
        </div>
      )}

      {feedback && (
        <div className="flex items-center gap-2 rounded-[2px] border border-beesa-ok/35 bg-beesa-ok-soft px-4 py-3 text-xs text-beesa-ok">
          <CheckCircle2 className="h-4 w-4 shrink-0" strokeWidth={1.6} />
          <span>{feedback}</span>
        </div>
      )}

      {conflictWarning && (
        <div className="flex items-center gap-2 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft px-4 py-3 text-xs text-beesa-amber-hover">
          <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.6} />
          <span>{conflictWarning}</span>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-[2px] border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.6} />
          <span>{error}</span>
        </div>
      )}

      {/* Ledger Table */}
      <div className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface">
        <div className="overflow-x-auto">
          <table className="min-w-full border-collapse text-left text-[13px]">
            <thead className="bg-beesa-surface-alt text-[10.5px] font-bold uppercase tracking-[0.08em] text-beesa-muted">
              <tr>
                {showBulkSelection && (
                  <th className="w-10 border-b border-beesa-border px-4 py-3">
                    <input
                      type="checkbox"
                      aria-label="Pilih semua baris di halaman ini"
                      checked={allVisibleSelected}
                      onChange={toggleSelectAllVisible}
                      className="h-3.5 w-3.5 accent-[#D97706]"
                    />
                  </th>
                )}
                <th className="border-b border-beesa-border px-4 py-3">No. Transaksi</th>
                <th className="border-b border-beesa-border px-4 py-3">Tanggal</th>
                <th className="border-b border-beesa-border px-4 py-3">Kota</th>
                <th className="border-b border-beesa-border px-4 py-3">Produk</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Qty</th>
                <th className="border-b border-beesa-border px-4 py-3 text-right">Harga Satuan</th>
                <th className="border-b border-beesa-border px-4 py-3">Kanal</th>
                <th className="border-b border-beesa-border px-4 py-3">Sumber</th>
                <th className="border-b border-beesa-border px-4 py-3">Status</th>
                {showActionColumn && (
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Aksi</th>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-beesa-border">
              {loading ? (
                <tr>
                  <td colSpan={colSpan} className="px-4 py-10 text-center text-xs text-beesa-muted">
                    Memuat daftar persetujuan...
                  </td>
                </tr>
              ) : records.length === 0 ? (
                <tr>
                  <td colSpan={colSpan} className="px-4 py-10 text-center text-xs text-beesa-muted">
                    Tidak ada catatan penjualan pada status ini.
                  </td>
                </tr>
              ) : (
                records.map((row) => {
                  const isBusy = actionId === row.id || bulkBusy;
                  const isChecked = selectedIds.includes(row.id);
                  return (
                    <tr
                      key={row.id}
                      className={
                        isChecked ? 'bg-beesa-amber-soft/50' : 'hover:bg-beesa-surface-alt/70'
                      }
                    >
                      {showBulkSelection && (
                        <td className="px-4 py-3">
                          <input
                            type="checkbox"
                            aria-label={`Pilih transaksi ${row.trx_id || row.id}`}
                            checked={isChecked}
                            onChange={() => toggleSelectRow(row.id)}
                            className="h-3.5 w-3.5 accent-[#D97706]"
                          />
                        </td>
                      )}
                      <td className="whitespace-nowrap px-4 py-3 text-xs font-semibold text-beesa-ink tabular-nums">
                        {row.trx_id || `#${row.id}`}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-beesa-muted tabular-nums">
                        {row.tanggal || '-'}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs font-semibold text-beesa-ink">
                        {row.kota || '-'}
                      </td>
                      <td className="px-4 py-3 text-xs text-beesa-ink">
                        {row.produk || '-'}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right text-xs text-beesa-ink tabular-nums">
                        {row.qty ?? '-'}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right text-xs text-beesa-ink tabular-nums">
                        {formatIDR(row.harga_satuan)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-beesa-muted">
                        {row.kanal || '-'}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-beesa-muted">
                        {row.source_system}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <StatusBadge status={row.approval_status} />
                      </td>
                      {showActionColumn && (
                        <td className="whitespace-nowrap px-4 py-3 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleDecision(row.id, 'APPROVED')}
                              className="inline-flex items-center gap-1 rounded-[2px] bg-beesa-ok px-2.5 py-1 text-[11px] font-semibold text-white hover:opacity-90 disabled:opacity-50"
                            >
                              <Check className="h-3 w-3" strokeWidth={1.7} />
                              <span>Setujui</span>
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleDecision(row.id, 'REJECTED')}
                              className="inline-flex items-center gap-1 rounded-[2px] bg-rose-700 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-800 disabled:opacity-50"
                            >
                              <X className="h-3 w-3" strokeWidth={1.7} />
                              <span>Tolak</span>
                            </button>
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination Footer */}
        <div className="flex flex-col gap-3 border-t border-beesa-border bg-beesa-surface-alt px-4 py-3 text-xs text-beesa-muted sm:flex-row sm:items-center sm:justify-between">
          <div>
            Menampilkan{' '}
            <strong className="text-beesa-ink tabular-nums">
              {startItem}&ndash;{endItem}
            </strong>{' '}
            dari <strong className="text-beesa-ink tabular-nums">{totalCount}</strong>{' '}
            transaksi (Halaman {currentPage} / {totalPages})
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={!hasPrev || loading || bulkBusy}
              onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
              className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:cursor-not-allowed disabled:opacity-45"
            >
              <ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.6} />
              <span>Sebelumnya</span>
            </button>
            <button
              type="button"
              disabled={!hasNext || loading || bulkBusy}
              onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
              className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-1 font-semibold text-beesa-ink hover:border-beesa-slate-deep disabled:cursor-not-allowed disabled:opacity-45"
            >
              <span>Berikutnya</span>
              <ChevronRight className="h-3.5 w-3.5" strokeWidth={1.6} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
