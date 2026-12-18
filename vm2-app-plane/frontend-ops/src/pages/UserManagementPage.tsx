import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Edit3,
  Info,
  Plus,
  RefreshCw,
  ShieldAlert,
  Store,
  Trash2,
  UserCheck,
  UserX,
  X,
} from 'lucide-react';
import {
  BRANCH_OPTIONS,
  canManageUsers,
  createUser,
  deleteUser,
  fetchUsers,
  formatDateTime,
  getPipelineHealth,
  ManagedUser,
  PipelineHealth,
  SCOPE_ROLES,
  ScopeContext,
  updateUser,
  UserScopeRole,
} from '../services/api';
import { fetchSellers, ShopSeller } from '../services/shopApi';

interface UserManagementPageProps {
  scopeContext: ScopeContext;
  currentUserId: number;
  authEnabled?: boolean;
}

const ROLE_LABELS: Record<UserScopeRole, string> = {
  executive: 'Eksekutif',
  supervisor: 'Supervisor',
  operator: 'Operator',
  regional: 'Analis Regional',
};

const ROLE_DESCRIPTIONS: Record<UserScopeRole, string> = {
  executive: 'Akses penuh + Kelola Pengguna',
  regional: 'Dashboard & Bee Assistant cabang',
  supervisor: 'Persetujuan Data & Pesanan cabang',
  operator: 'Input Penjualan & Pesan Pelanggan',
};

const CONCRETE_BRANCHES = BRANCH_OPTIONS.filter((b) => b !== 'ALL');

export const UserManagementPage: React.FC<UserManagementPageProps> = ({
  scopeContext,
  currentUserId,
  authEnabled = true,
}) => {
  const allowed = canManageUsers(scopeContext.scope);

  const [activeTab, setActiveTab] = useState<'users' | 'branches' | 'integrations'>('users');
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [sellers, setSellers] = useState<ShopSeller[]>([]);
  const [pipelineHealth, setPipelineHealth] = useState<PipelineHealth | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Add user form state
  const [showAddForm, setShowAddForm] = useState(false);
  const [newEmail, setNewEmail] = useState('');
  const [newName, setNewName] = useState('');
  const [newRole, setNewRole] = useState<UserScopeRole>('operator');
  const [newBranch, setNewBranch] = useState<string>('Jakarta');

  // Inline edit user state
  const [editingUserId, setEditingUserId] = useState<number | null>(null);
  const [editName, setEditName] = useState('');
  const [editRole, setEditRole] = useState<UserScopeRole>('operator');
  const [editBranch, setEditBranch] = useState<string>('Jakarta');

  // Inline delete confirmation state
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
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

  const loadAll = useCallback(async () => {
    if (!allowed) return;
    setLoading(true);
    setError(null);
    try {
      const [usersRes, sellersRes, healthRes] = await Promise.allSettled([
        fetchUsers(scopeContext),
        fetchSellers(),
        getPipelineHealth(scopeContext),
      ]);

      if (usersRes.status === 'fulfilled') {
        setUsers(usersRes.value);
      } else {
        setError(
          usersRes.reason instanceof Error
            ? usersRes.reason.message
            : 'Gagal memuat daftar pengguna.'
        );
      }

      if (sellersRes.status === 'fulfilled') {
        setSellers(sellersRes.value);
      }
      if (healthRes.status === 'fulfilled') {
        setPipelineHealth(healthRes.value);
      }
    } finally {
      setLoading(false);
    }
  }, [allowed, scopeContext]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (!allowed) {
    return (
      <div className="space-y-6">
        <h1 className="text-[22px] font-semibold tracking-tight text-beesa-ink sm:text-[24px]">
          Kelola Pengguna
        </h1>
        <div
          role="status"
          className="flex items-start gap-3 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft p-5 text-xs text-beesa-ink"
        >
          <ShieldAlert
            className="mt-0.5 h-5 w-5 shrink-0 text-beesa-amber"
            strokeWidth={1.6}
          />
          <div>
            <p className="font-semibold text-beesa-ink">
              Akses Terbatas untuk Eksekutif
            </p>
            <p className="mt-1 leading-relaxed text-beesa-muted">
              Hanya akun dengan peran{' '}
              <strong className="text-beesa-ink">Eksekutif</strong> yang dapat
              menambah, mengubah, atau menonaktifkan pengguna dashboard.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newEmail.trim() || busy) return;
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      const created = await createUser(scopeContext, {
        email: newEmail.trim(),
        name: newName.trim(),
        role: newRole,
        branch_id: newRole === 'executive' ? 'ALL' : newBranch,
      });
      setUsers((prev) => [...prev, created]);
      setFeedback(`Akun ${created.email} berhasil ditambahkan.`);
      setNewEmail('');
      setNewName('');
      setNewRole('operator');
      setNewBranch('Jakarta');
      setShowAddForm(false);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Gagal menambahkan pengguna.'
      );
    } finally {
      setBusy(false);
    }
  };

  const startEdit = (user: ManagedUser) => {
    setConfirmDeleteId(null);
    setEditingUserId(user.id);
    setEditName(user.name);
    setEditRole(user.role);
    setEditBranch(user.role === 'executive' ? 'Jakarta' : user.branch_id);
  };

  const handleSaveEdit = async (userId: number) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      const updated = await updateUser(scopeContext, userId, {
        name: editName.trim(),
        role: editRole,
        branch_id: editRole === 'executive' ? 'ALL' : editBranch,
      });
      setUsers((prev) => prev.map((u) => (u.id === userId ? updated : u)));
      setEditingUserId(null);
      setFeedback(`Peran & cabang untuk ${updated.email} diperbarui.`);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Gagal memperbarui data pengguna.'
      );
    } finally {
      setBusy(false);
    }
  };

  const handleToggleActive = async (user: ManagedUser) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      const updated = await updateUser(scopeContext, user.id, {
        is_active: !user.is_active,
      });
      setUsers((prev) => prev.map((u) => (u.id === user.id ? updated : u)));
      setFeedback(
        `Akun ${updated.email} sekarang ${
          updated.is_active ? 'Aktif' : 'Nonaktif'
        }.`
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Gagal mengubah status pengguna.'
      );
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteUser = async (user: ManagedUser) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    setFeedback(null);
    try {
      await deleteUser(scopeContext, user.id);
      setUsers((prev) => prev.filter((u) => u.id !== user.id));
      setConfirmDeleteId(null);
      setFeedback(`Akun ${user.email} dihapus dari daftar pengguna.`);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Gagal menghapus pengguna.'
      );
    } finally {
      setBusy(false);
    }
  };

  const activeCount = users.filter((u) => u.is_active).length;
  const roleCounts = SCOPE_ROLES.map((role) => ({
    role,
    label: ROLE_LABELS[role],
    desc: ROLE_DESCRIPTIONS[role],
    count: users.filter((u) => u.role === role).length,
  }));
  const pipelineHealthy =
    pipelineHealth?.status === 'healthy' || Boolean(pipelineHealth?.within_sla);

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div ref={infoRef} className="relative inline-flex items-center gap-2">
          <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[24px]">
            Kelola Pengguna
          </h1>
          <button
            type="button"
            onClick={() => setInfoOpen((prev) => !prev)}
            aria-expanded={infoOpen}
            aria-label="Informasi Kelola Pengguna"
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
              aria-label="Keterangan Kelola Pengguna"
              className="absolute left-0 top-full z-30 mt-2 w-96 max-w-[calc(100vw-2rem)] rounded-[2px] border border-beesa-amber/40 bg-beesa-surface px-3.5 py-2.5 text-xs leading-relaxed text-beesa-muted shadow-md"
            >
              Atur akun Google &amp; hak akses cabang, lihat cabang terhubung, serta status integrasi sistem.
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadAll()}
            title="Muat Ulang"
            aria-label="Muat Ulang"
            className="inline-flex h-8 w-8 items-center justify-center rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-50"
          >
            <RefreshCw
              className={`h-[18px] w-[18px] ${loading ? 'animate-spin' : ''}`}
              strokeWidth={1.8}
            />
          </button>

          {activeTab === 'users' && (
            <button
              type="button"
              onClick={() => {
                setShowAddForm((prev) => !prev);
                setError(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-[2px] border border-beesa-amber bg-beesa-amber px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-beesa-amber-hover"
            >
              {showAddForm ? (
                <>
                  <X className="h-3.5 w-3.5" strokeWidth={1.8} />
                  <span>Tutup Form</span>
                </>
              ) : (
                <>
                  <Plus className="h-3.5 w-3.5" strokeWidth={1.8} />
                  <span>Tambah Akun</span>
                </>
              )}
            </button>
          )}
        </div>
      </div>

      {/* 3 Tabs (NO Log Aktivitas) */}
      <div className="flex flex-wrap gap-6 border-b border-beesa-border text-xs">
        <button
          type="button"
          onClick={() => setActiveTab('users')}
          className={`border-b-2 pb-2.5 transition ${
            activeTab === 'users'
              ? 'border-beesa-slate-deep font-semibold text-beesa-ink'
              : 'border-transparent text-beesa-muted hover:text-beesa-ink'
          }`}
        >
          Pengguna &amp; Hak Akses ({users.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('branches')}
          className={`border-b-2 pb-2.5 transition ${
            activeTab === 'branches'
              ? 'border-beesa-slate-deep font-semibold text-beesa-ink'
              : 'border-transparent text-beesa-muted hover:text-beesa-ink'
          }`}
        >
          Cabang Terhubung ({sellers.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('integrations')}
          className={`border-b-2 pb-2.5 transition ${
            activeTab === 'integrations'
              ? 'border-beesa-slate-deep font-semibold text-beesa-ink'
              : 'border-transparent text-beesa-muted hover:text-beesa-ink'
          }`}
        >
          Integrasi &amp; Sinkronisasi
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-[2px] border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-900"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.8} />
          <span>{error}</span>
        </div>
      )}

      {feedback && (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-[2px] border border-emerald-300 bg-beesa-ok-soft px-4 py-3 text-xs text-beesa-ok"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.8} />
          <span>{feedback}</span>
        </div>
      )}

      {/* Tab 1: Pengguna & Hak Akses (2-Column Mockup 5 Style) */}
      {activeTab === 'users' && (
        <div className="space-y-5">
          {showAddForm && (
            <form
              onSubmit={handleCreateUser}
              className="rounded-[2px] border border-beesa-border bg-beesa-surface p-5"
            >
              <h3 className="text-sm font-semibold text-beesa-ink">
                Daftarkan Akun Google Baru
              </h3>
              <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
                    Email Google
                  </label>
                  <input
                    type="email"
                    required
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    placeholder="nama@gmail.com"
                    className="mt-1.5 w-full rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
                    Nama Tampilan (Opsional)
                  </label>
                  <input
                    type="text"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="Otomatis terisi saat login"
                    className="mt-1.5 w-full rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-2 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
                    Peran
                  </label>
                  <select
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value as UserScopeRole)}
                    className="mt-1.5 w-full rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-2 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none"
                  >
                    {SCOPE_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {ROLE_LABELS[r]}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold uppercase tracking-[0.04em] text-beesa-muted">
                    Cabang
                  </label>
                  <select
                    disabled={newRole === 'executive'}
                    value={newRole === 'executive' ? 'ALL' : newBranch}
                    onChange={(e) => setNewBranch(e.target.value)}
                    className="mt-1.5 w-full rounded-[2px] border border-beesa-border bg-beesa-surface px-3 py-2 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:cursor-not-allowed disabled:bg-beesa-surface-alt disabled:opacity-70"
                  >
                    {newRole === 'executive' ? (
                      <option value="ALL">Semua Cabang</option>
                    ) : (
                      CONCRETE_BRANCHES.map((branch) => (
                        <option key={branch} value={branch}>
                          {branch}
                        </option>
                      ))
                    )}
                  </select>
                </div>
              </div>

              <div className="mt-4 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowAddForm(false)}
                  className="rounded-[2px] border border-beesa-border bg-beesa-surface px-3.5 py-2 text-xs font-semibold text-beesa-muted hover:text-beesa-ink"
                >
                  Batal
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-[2px] border border-beesa-slate bg-beesa-slate-deep px-4 py-2 text-xs font-semibold text-white transition hover:bg-beesa-slate disabled:opacity-50"
                >
                  {busy ? 'Menyimpan...' : 'Simpan Akun'}
                </button>
              </div>
            </form>
          )}

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            {/* Left 2 Columns: User CRUD Ledger */}
            <div className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface lg:col-span-2">
              <div className="flex items-center justify-between border-b border-beesa-border bg-beesa-surface-alt px-4 py-2.5 text-xs text-beesa-muted">
                <span>
                  Total:{' '}
                  <strong className="tabular-nums text-beesa-ink">
                    {users.length}
                  </strong>{' '}
                  akun ({activeCount} aktif)
                </span>
                <span>Google Auth Whitelist</span>
              </div>

              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-beesa-border text-left text-xs">
                  <thead className="bg-beesa-surface-alt font-bold uppercase tracking-[0.04em] text-beesa-muted">
                    <tr>
                      <th className="px-4 py-3">Pengguna</th>
                      <th className="px-4 py-3">Peran &amp; Cabang</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Login Terakhir</th>
                      <th className="px-4 py-3 text-right">Aksi</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-beesa-border">
                    {users.length === 0 ? (
                      <tr>
                        <td
                          colSpan={5}
                          className="px-4 py-8 text-center text-beesa-muted"
                        >
                          {loading
                            ? 'Memuat daftar pengguna...'
                            : 'Belum ada akun terdaftar.'}
                        </td>
                      </tr>
                    ) : (
                      users.map((u) => {
                        const isSelf = u.id === currentUserId;
                        const isEditing = editingUserId === u.id;
                        const isConfirmingDelete = confirmDeleteId === u.id;
                        const initial = (u.name || u.email || '?')
                          .charAt(0)
                          .toUpperCase();

                        return (
                          <tr
                            key={u.id}
                            className="hover:bg-beesa-surface-alt/40"
                          >
                            <td className="px-4 py-3">
                              <div className="flex items-center gap-2.5">
                                {u.avatar_url ? (
                                  <img
                                    src={u.avatar_url}
                                    alt={u.name || u.email}
                                    referrerPolicy="no-referrer"
                                    className="h-7 w-7 shrink-0 rounded-[2px] border border-beesa-border object-cover"
                                  />
                                ) : (
                                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[2px] bg-beesa-slate-deep text-xs font-bold text-white">
                                    {initial}
                                  </span>
                                )}
                                <div className="min-w-0">
                                  {isEditing ? (
                                    <input
                                      type="text"
                                      value={editName}
                                      onChange={(e) => setEditName(e.target.value)}
                                      placeholder="Nama pengguna"
                                      className="w-40 rounded-[2px] border border-beesa-border px-2 py-1 text-xs text-beesa-ink focus:border-beesa-amber focus:outline-none"
                                    />
                                  ) : (
                                    <div className="flex items-center gap-1.5 font-semibold text-beesa-ink">
                                      <span className="truncate">
                                        {u.name || '-'}
                                      </span>
                                      {isSelf && (
                                        <span className="rounded-[2px] bg-beesa-amber-soft px-1.5 py-0.5 text-xs font-bold uppercase text-beesa-amber-hover">
                                          Anda
                                        </span>
                                      )}
                                    </div>
                                  )}
                                  <p className="truncate text-xs text-beesa-muted">
                                    {u.email}
                                  </p>
                                </div>
                              </div>
                            </td>

                            <td className="px-4 py-3">
                              {isEditing ? (
                                <div className="space-y-1.5">
                                  <select
                                    value={editRole}
                                    onChange={(e) =>
                                      setEditRole(e.target.value as UserScopeRole)
                                    }
                                    className="w-full rounded-[2px] border border-beesa-border bg-beesa-surface px-2 py-1 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none"
                                  >
                                    {SCOPE_ROLES.map((r) => (
                                      <option key={r} value={r}>
                                        {ROLE_LABELS[r]}
                                      </option>
                                    ))}
                                  </select>
                                  <select
                                    disabled={editRole === 'executive'}
                                    value={
                                      editRole === 'executive' ? 'ALL' : editBranch
                                    }
                                    onChange={(e) => setEditBranch(e.target.value)}
                                    className="w-full rounded-[2px] border border-beesa-border bg-beesa-surface px-2 py-1 text-xs font-medium text-beesa-ink focus:border-beesa-amber focus:outline-none disabled:cursor-not-allowed disabled:bg-beesa-surface-alt disabled:opacity-60"
                                  >
                                    {editRole === 'executive' ? (
                                      <option value="ALL">Semua Cabang</option>
                                    ) : (
                                      CONCRETE_BRANCHES.map((branch) => (
                                        <option key={branch} value={branch}>
                                          {branch}
                                        </option>
                                      ))
                                    )}
                                  </select>
                                </div>
                              ) : (
                                <div>
                                  <span className="inline-block rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-2 py-0.5 text-xs font-semibold text-beesa-ink">
                                    {ROLE_LABELS[u.role] ?? u.role}
                                  </span>
                                  <div className="mt-0.5 text-xs text-beesa-muted">
                                    {u.branch_id === 'ALL'
                                      ? 'Semua Cabang'
                                      : u.branch_id}
                                  </div>
                                </div>
                              )}
                            </td>

                            <td className="px-4 py-3">
                              <span
                                className={`inline-block rounded-[2px] px-2 py-0.5 text-xs font-bold uppercase ${
                                  u.is_active
                                    ? 'bg-beesa-ok-soft text-beesa-ok'
                                    : 'bg-rose-50 text-rose-800'
                                }`}
                              >
                                {u.is_active ? 'Aktif' : 'Nonaktif'}
                              </span>
                            </td>

                            <td className="px-4 py-3 text-xs text-beesa-muted">
                              {u.last_login_at
                                ? formatDateTime(u.last_login_at)
                                : 'Belum pernah'}
                            </td>

                            <td className="px-4 py-3 text-right">
                              {isEditing ? (
                                <div className="inline-flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => void handleSaveEdit(u.id)}
                                    className="rounded-[2px] bg-beesa-amber px-2.5 py-1 text-xs font-semibold text-white hover:bg-beesa-amber-hover disabled:opacity-50"
                                  >
                                    Simpan
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setEditingUserId(null)}
                                    className="rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 py-1 text-xs font-semibold text-beesa-muted hover:text-beesa-ink"
                                  >
                                    Batal
                                  </button>
                                </div>
                              ) : isConfirmingDelete ? (
                                <div className="inline-flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => void handleDeleteUser(u)}
                                    className="rounded-[2px] bg-rose-700 px-2.5 py-1 text-xs font-semibold text-white hover:bg-rose-800 disabled:opacity-50"
                                  >
                                    Konfirmasi Hapus
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setConfirmDeleteId(null)}
                                    className="rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 py-1 text-xs font-semibold text-beesa-muted hover:text-beesa-ink"
                                  >
                                    Batal
                                  </button>
                                </div>
                              ) : (
                                <div className="inline-flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => startEdit(u)}
                                    title="Ubah peran atau cabang"
                                    className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-2 py-1 text-xs font-semibold text-beesa-ink hover:border-beesa-amber disabled:opacity-50"
                                  >
                                    <Edit3 className="h-3 w-3" strokeWidth={1.7} />
                                    <span>Edit</span>
                                  </button>

                                  <button
                                    type="button"
                                    disabled={busy || isSelf}
                                    title={
                                      isSelf
                                        ? 'Tidak dapat menonaktifkan akun Anda sendiri'
                                        : u.is_active
                                          ? 'Nonaktifkan akses'
                                          : 'Aktifkan kembali'
                                    }
                                    onClick={() => void handleToggleActive(u)}
                                    className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface px-2 py-1 text-xs font-semibold text-beesa-ink hover:border-beesa-amber disabled:cursor-not-allowed disabled:opacity-45"
                                  >
                                    {u.is_active ? (
                                      <>
                                        <UserX
                                          className="h-3 w-3 text-rose-700"
                                          strokeWidth={1.7}
                                        />
                                        <span>Nonaktifkan</span>
                                      </>
                                    ) : (
                                      <>
                                        <UserCheck
                                          className="h-3 w-3 text-beesa-ok"
                                          strokeWidth={1.7}
                                        />
                                        <span>Aktifkan</span>
                                      </>
                                    )}
                                  </button>

                                  <button
                                    type="button"
                                    disabled={busy || isSelf}
                                    title={
                                      isSelf
                                        ? 'Tidak dapat menghapus akun Anda sendiri'
                                        : 'Hapus akun'
                                    }
                                    onClick={() => {
                                      setEditingUserId(null);
                                      setConfirmDeleteId(u.id);
                                    }}
                                    className="inline-flex items-center rounded-[2px] border border-beesa-border bg-beesa-surface p-1 text-rose-700 hover:border-rose-400 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-45"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" strokeWidth={1.7} />
                                  </button>
                                </div>
                              )}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Right Column: Role Summary & Integration Status (Mockup 5 Right Cards) */}
            <div className="space-y-4">
              <section className="space-y-3 rounded-[2px] border border-beesa-border bg-beesa-surface p-4 text-xs">
                <h2 className="border-b border-beesa-border pb-2 text-sm font-semibold text-beesa-ink">
                  Peran &amp; Akses Cepat
                </h2>
                {roleCounts.map((rc) => (
                  <div
                    key={rc.role}
                    className="flex items-center justify-between gap-2"
                  >
                    <div>
                      <div className="font-semibold text-beesa-ink">
                        {rc.label}
                      </div>
                      <div className="text-beesa-muted">{rc.desc}</div>
                    </div>
                    <strong className="shrink-0 tabular-nums text-beesa-ink">
                      {rc.count} Akun
                    </strong>
                  </div>
                ))}
              </section>

              <section className="space-y-2.5 rounded-[2px] border border-beesa-border bg-beesa-surface p-4 text-xs">
                <h2 className="border-b border-beesa-border pb-2 text-sm font-semibold text-beesa-ink">
                  Ringkasan Integrasi
                </h2>
                <div className="flex items-center justify-between">
                  <span className="text-beesa-muted">Cabang Etalase</span>
                  <strong className="text-beesa-ok">
                    {sellers.length} Cabang Aktif
                  </strong>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-beesa-muted">Airflow ELT</span>
                  <strong
                    className={
                      pipelineHealthy
                        ? 'text-beesa-ok'
                        : 'text-beesa-amber-hover'
                    }
                  >
                    {pipelineHealth
                      ? pipelineHealthy
                        ? 'Terkini'
                        : 'Perlu Sinkronisasi'
                      : '...'}
                  </strong>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-beesa-muted">Google OAuth Login</span>
                  <strong className={authEnabled ? 'text-beesa-ok' : 'text-beesa-muted'}>
                    {authEnabled ? 'Aktif' : 'Mode Header Dev'}
                  </strong>
                </div>
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => setActiveTab('integrations')}
                    className="w-full rounded-[2px] border border-beesa-border px-3 py-1.5 font-semibold text-beesa-ink hover:border-beesa-slate-deep hover:bg-beesa-surface-alt"
                  >
                    Lihat Detail Integrasi
                  </button>
                </div>
              </section>
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: Cabang Terhubung (Live from app.shop_sellers) */}
      {activeTab === 'branches' && (
        <section className="overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface">
          <div className="flex items-center justify-between border-b border-beesa-border bg-beesa-surface-alt px-4 py-2.5 text-xs text-beesa-muted">
            <span>
              Cabang Kopibara Terdaftar (<code className="text-beesa-ink">app.shop_sellers</code>)
            </span>
            <strong className="text-beesa-ink">{sellers.length} Cabang</strong>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-beesa-surface-alt font-bold uppercase tracking-[0.04em] text-beesa-muted">
                <tr>
                  <th className="border-b border-beesa-border px-4 py-3">Cabang</th>
                  <th className="border-b border-beesa-border px-4 py-3">Kota &amp; Kategori</th>
                  <th className="border-b border-beesa-border px-4 py-3">WhatsApp Cabang</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Produk / Menipis</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Rating</th>
                  <th className="border-b border-beesa-border px-4 py-3 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-beesa-border">
                {sellers.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-beesa-muted">
                      {loading ? 'Memuat daftar cabang...' : 'Belum ada data cabang.'}
                    </td>
                  </tr>
                ) : (
                  sellers.map((s) => (
                    <tr key={s.id} className="hover:bg-beesa-surface-alt/60">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <Store className="h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.7} />
                          <div>
                            <div className="font-semibold text-beesa-ink">{s.name}</div>
                            <div className="font-mono text-beesa-muted">{s.id}</div>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-beesa-ink">
                        {s.kota} &middot; {s.category}
                      </td>
                      <td className="px-4 py-3 font-mono text-beesa-muted">
                        {s.whatsapp_phone || '-'}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-beesa-ink">
                        {s.product_count ?? '-'} SKU{' '}
                        {(s.low_stock_count ?? 0) > 0 && (
                          <span className="ml-1 rounded-[2px] bg-beesa-amber-soft px-1.5 py-0.5 font-semibold text-beesa-amber-hover">
                            {s.low_stock_count} menipis
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right font-semibold tabular-nums text-beesa-ink">
                        {s.rating}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <span className="rounded-[2px] bg-beesa-ok-soft px-2 py-0.5 font-bold uppercase text-beesa-ok">
                          Aktif
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Tab 3: Integrasi & Sinkronisasi */}
      {activeTab === 'integrations' && (
        <section className="divide-y divide-beesa-border rounded-[2px] border border-beesa-border bg-beesa-surface">
          <div className="flex flex-col justify-between gap-2 px-5 py-4 sm:flex-row sm:items-center">
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-beesa-ink">
                <Activity className="h-4 w-4 text-beesa-teal" strokeWidth={1.8} />
                <span>Airflow ELT Pipeline (VM 1 Medallion DuckDB)</span>
              </div>
              <p className="mt-0.5 text-xs text-beesa-muted">
                Pembaruan terakhir:{' '}
                {pipelineHealth?.last_loaded_at
                  ? formatDateTime(pipelineHealth.last_loaded_at)
                  : 'Memeriksa...'}{' '}
                &middot; {pipelineHealth?.freshness?.length ?? 0} kelompok data terpantau
              </p>
            </div>
            <span
              className={`self-start rounded-[2px] px-2.5 py-1 text-xs font-bold uppercase sm:self-center ${
                pipelineHealthy
                  ? 'bg-beesa-ok-soft text-beesa-ok'
                  : 'bg-beesa-amber-soft text-beesa-amber-hover'
              }`}
            >
              {pipelineHealthy ? 'Terkini (SLA Aktif)' : 'Perlu Sinkronisasi'}
            </span>
          </div>

          <div className="flex flex-col justify-between gap-2 px-5 py-4 sm:flex-row sm:items-center">
            <div>
              <div className="text-sm font-semibold text-beesa-ink">
                Website Etalase Kopibara
              </div>
              <p className="mt-0.5 text-xs text-beesa-muted">
                Etalase storefront multi-cabang ({sellers.length} cabang aktif) tersinkron langsung ke Pesanan &amp; Produk
              </p>
            </div>
            <span className="self-start rounded-[2px] bg-beesa-ok-soft px-2.5 py-1 text-xs font-bold uppercase text-beesa-ok sm:self-center">
              Terhubung
            </span>
          </div>

          <div className="flex flex-col justify-between gap-2 px-5 py-4 sm:flex-row sm:items-center">
            <div>
              <div className="text-sm font-semibold text-beesa-ink">
                Google OAuth Login &amp; RBAC
              </div>
              <p className="mt-0.5 text-xs text-beesa-muted">
                Kontrol akses sesi login berbasis whitelist <code className="text-beesa-ink">app.users</code>
              </p>
            </div>
            <span
              className={`self-start rounded-[2px] px-2.5 py-1 text-xs font-bold uppercase sm:self-center ${
                authEnabled
                  ? 'bg-beesa-ok-soft text-beesa-ok'
                  : 'bg-beesa-surface-alt text-beesa-muted'
              }`}
            >
              {authEnabled ? 'Aktif' : 'Mode Header'}
            </span>
          </div>

          <div className="flex flex-col justify-between gap-2 px-5 py-4 sm:flex-row sm:items-center">
            <div>
              <div className="text-sm font-semibold text-beesa-ink">
                Otomasi n8n, Notifikasi WAHA &amp; Kurir 3PL
              </div>
              <p className="mt-0.5 text-xs text-beesa-muted">
                Webhook notifikasi pesanan WhatsApp, simulasi pengiriman 3PL, Bee Assistant &amp; Kafi Barista
              </p>
            </div>
            <span className="self-start rounded-[2px] bg-beesa-teal-soft px-2.5 py-1 text-xs font-bold uppercase text-beesa-teal sm:self-center">
              Terintegrasi
            </span>
          </div>
        </section>
      )}
    </div>
  );
};
