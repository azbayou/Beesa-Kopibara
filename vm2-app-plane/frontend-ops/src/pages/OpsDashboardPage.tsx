import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  DollarSign,
  Download,
  Package,
  RefreshCw,
  ShoppingCart,
  TrendingUp,
  X,
} from 'lucide-react';
import { DateRangePicker } from '../components/DateRangePicker';
import {
  ChannelSummaryRow,
  ChannelTrendPoint,
  DashboardData,
  getDashboardData,
  getPipelineHealth,
  PipelineHealth,
  ScopeContext,
} from '../services/api';

interface OpsDashboardPageProps {
  scopeContext: ScopeContext;
  containerWidth?: number;
  onNavigate?: (page: 'inventory' | 'orders') => void;
}

const CHART_COLORS = ['#0F172A', '#D97706', '#0F766E', '#475569', '#F59E0B'];

const KANAL_META: Record<
  string,
  { label: string; shortLabel: string; color: string }
> = {
  marketplace: { label: 'Marketplace', shortLabel: 'Marketplace', color: '#D97706' },
  toko: { label: 'Toko (Offline)', shortLabel: 'Toko', color: '#0F172A' },
  web: { label: 'Website', shortLabel: 'Website', color: '#0F766E' },
  unknown: { label: 'Lainnya', shortLabel: 'Lainnya', color: '#64748B' },
};

const SUMMARY_TABLE_LABELS: Record<string, string> = {
  mart_regional_sales: 'Ringkasan per Cabang',
  mart_product_sales: 'Ringkasan per Produk',
  mart_channel_sales: 'Ringkasan per Kanal',
  mart_executive_kpi: 'Ringkasan Eksekutif',
  gold_omzet_harian: 'Omzet Harian',
  gold_omzet_kanal_harian: 'Omzet Harian per Kanal',
  stg_sales_transactions: 'Transaksi Tervalidasi',
  raw_sales_transactions: 'Catatan Masuk',
};

function formatIDR(value: number): string {
  return new Intl.NumberFormat('id-ID', {
    style: 'currency',
    currency: 'IDR',
    maximumFractionDigits: 0,
  }).format(value);
}

function formatCompactIDR(value: number): string {
  if (value >= 1_000_000_000) {
    return `Rp ${(value / 1_000_000_000).toFixed(2).replace('.', ',')} M`;
  }
  if (value >= 1_000_000) {
    return `Rp ${(value / 1_000_000).toFixed(1).replace('.', ',')} jt`;
  }
  if (value >= 1_000) {
    return `Rp ${Math.round(value / 1_000)} rb`;
  }
  return formatIDR(value);
}

function formatNumber(value: number): string {
  return new Intl.NumberFormat('id-ID').format(value);
}

function formatTimestamp(ts?: string | null): string {
  if (!ts) return 'Belum tersedia';
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return ts;
  return date.toLocaleString('id-ID', {
    dateStyle: 'medium',
    timeStyle: 'short',
  });
}

function humanizeSummaryKey(key: string): string {
  return SUMMARY_TABLE_LABELS[key] || key.replace(/_/g, ' ');
}

function kanalInfo(kanal: string) {
  return KANAL_META[kanal.toLowerCase()] ?? {
    label: kanal,
    shortLabel: kanal,
    color: '#475569',
  };
}

function downloadCsv(filename: string, rows: (string | number)[][]): void {
  const csvContent = rows
    .map((row) =>
      row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(',')
    )
    .join('\n');
  const blob = new Blob(['\uFEFF' + csvContent], {
    type: 'text/csv;charset=utf-8;',
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export const OpsDashboardPage: React.FC<OpsDashboardPageProps> = ({
  scopeContext,
  containerWidth,
  onNavigate,
}) => {
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [health, setHealth] = useState<PipelineHealth | null>(null);
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [kanalFilter, setKanalFilter] = useState<string>('ALL');
  const [branchViewMode, setBranchViewMode] = useState<'bar' | 'table'>('bar');
  const [showAllProducts, setShowAllProducts] = useState(false);
  const [hoveredTrendIdx, setHoveredTrendIdx] = useState<number | null>(null);
  const [freshnessModalOpen, setFreshnessModalOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [dashRes, healthRes] = await Promise.allSettled([
        getDashboardData(scopeContext, {
          startDate: startDate || undefined,
          endDate: endDate || undefined,
          kanal: kanalFilter === 'ALL' ? undefined : kanalFilter,
        }),
        getPipelineHealth(scopeContext),
      ]);

      if (dashRes.status === 'fulfilled') {
        setDashboard(dashRes.value);
      } else {
        setError(
          dashRes.reason instanceof Error
            ? dashRes.reason.message
            : 'Gagal memuat data ringkasan bisnis.'
        );
      }

      if (healthRes.status === 'fulfilled') {
        setHealth(healthRes.value);
      } else {
        setHealth({
          status: 'unhealthy',
          freshness: [],
          detail:
            healthRes.reason instanceof Error
              ? healthRes.reason.message
              : 'Status pembaruan data belum dapat dimuat.',
        });
      }
    } finally {
      setLoading(false);
    }
  }, [endDate, kanalFilter, scopeContext, startDate]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const totalOmzet = dashboard?.total_omzet ?? 0;
  const totalUnit = dashboard?.total_unit ?? 0;
  const totalTransaksi = dashboard?.total_transaksi ?? 0;
  const avgOrderValue =
    dashboard?.avg_order_value ??
    (totalTransaksi > 0 ? Math.round(totalOmzet / totalTransaksi) : 0);
  const isHealthy = health?.status === 'healthy' || Boolean(health?.within_sla);

  const regionalRows = dashboard?.regional_performance ?? [];
  const productRows = dashboard?.product_performance ?? [];
  const visibleProducts = showAllProducts ? productRows : productRows.slice(0, 5);
  const channelSummary: ChannelSummaryRow[] = dashboard?.channel_summary ?? [];
  const channelTrend: ChannelTrendPoint[] = dashboard?.channel_trend ?? [];
  const lowStockAlerts = dashboard?.low_stock_alerts ?? [];

  const maxRegionalOmzet = Math.max(
    1,
    ...regionalRows.map((row) => row.total_omzet || 0)
  );

  const kpiColsClass =
    typeof containerWidth === 'number'
      ? containerWidth >= 860
        ? 'grid-cols-4'
        : containerWidth >= 460
          ? 'grid-cols-2'
          : 'grid-cols-1'
      : 'grid-cols-1 sm:grid-cols-2 xl:grid-cols-4';

  const row2ColsClass =
    typeof containerWidth === 'number'
      ? containerWidth >= 860
        ? 'grid-cols-3'
        : 'grid-cols-1'
      : 'grid-cols-1 xl:grid-cols-3';

  const row3ColsClass =
    typeof containerWidth === 'number'
      ? containerWidth >= 960
        ? 'grid-cols-3'
        : containerWidth >= 600
          ? 'grid-cols-2'
          : 'grid-cols-1'
      : 'grid-cols-1 lg:grid-cols-3';

  const handleExportReport = () => {
    if (!dashboard) return;
    const rows: (string | number)[][] = [
      ['Ringkasan Dashboard Penjualan Beesa'],
      ['Periode', startDate || 'Awal', endDate || 'Sekarang'],
      ['Filter Kanal', kanalFilter],
      ['Total Omzet (IDR)', totalOmzet],
      ['Total Unit', totalUnit],
      ['Total Transaksi', totalTransaksi],
      ['Rata-rata Transaksi / AOV (IDR)', Math.round(avgOrderValue)],
      [],
      ['Distribusi Cabang', 'Transaksi', 'Unit', 'Omzet (IDR)'],
      ...regionalRows.map((r): (string | number)[] => [
        r.kota || '-',
        r.total_transaksi ?? 0,
        r.total_unit ?? 0,
        r.total_omzet ?? 0,
      ]),
      [],
      ['Performa Produk', 'Transaksi', 'Unit', 'Omzet (IDR)'],
      ...productRows.map((p): (string | number)[] => [
        p.produk || '-',
        p.total_transaksi ?? 0,
        p.total_unit ?? 0,
        p.total_omzet ?? 0,
      ]),
      [],
      ['Ringkasan Kanal', 'Transaksi', 'Unit', 'Omzet (IDR)', 'Porsi (%)'],
      ...channelSummary.map((c): (string | number)[] => [
        kanalInfo(c.kanal).label,
        c.total_transaksi ?? 0,
        c.total_unit ?? 0,
        c.total_omzet ?? 0,
        c.kontribusi_persen ?? 0,
      ]),
    ];
    const stamp = new Date().toISOString().slice(0, 10);
    downloadCsv(`beesa-laporan-penjualan-${stamp}.csv`, rows);
  };

  // Multi-line Trend SVG geometry
  const trendW = 640;
  const trendH = 220;
  const padL = 54;
  const padR = 16;
  const padT = 18;
  const padB = 28;
  const plotW = trendW - padL - padR;
  const plotH = trendH - padT - padB;
  const trendMax = Math.max(
    1,
    ...channelTrend.flatMap((pt) => [pt.marketplace, pt.toko, pt.web])
  );
  const stepX =
    channelTrend.length > 1 ? plotW / (channelTrend.length - 1) : 0;
  const xAt = (idx: number) =>
    channelTrend.length === 1 ? padL + plotW / 2 : padL + idx * stepX;
  const yAt = (val: number) => padT + plotH - (val / trendMax) * plotH;

  // Donut SVG geometry
  const channelTotalOmzet = channelSummary.reduce(
    (sum, c) => sum + (c.total_omzet || 0),
    0
  );
  const donutRadius = 52;
  const donutCirc = 2 * Math.PI * donutRadius;
  let cumulativeDash = 0;

  return (
    <div className="space-y-5">
      {/* Header & Filter Bar */}
      <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
        <div>
          <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-beesa-ink sm:text-[24px]">
            Dashboard Penjualan
          </h1>
          <p className="mt-0.5 text-xs text-beesa-muted">
            Ringkasan performa cabang &amp; kanal penjualan tervalidasi
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <DateRangePicker
            startDate={startDate}
            endDate={endDate}
            onChange={(nextStart, nextEnd) => {
              setStartDate(nextStart);
              setEndDate(nextEnd);
            }}
          />

          <select
            aria-label="Filter Kanal Penjualan"
            value={kanalFilter}
            onChange={(e) => setKanalFilter(e.target.value)}
            className="h-8 rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 text-xs font-semibold text-beesa-ink focus:border-beesa-amber focus:outline-none"
          >
            <option value="ALL">
              Semua Kanal ({channelSummary.length || 3})
            </option>
            <option value="marketplace">Marketplace</option>
            <option value="toko">Toko (Offline)</option>
            <option value="web">Website</option>
          </select>

          <button
            type="button"
            disabled={!dashboard}
            onClick={handleExportReport}
            className="inline-flex h-8 items-center gap-1.5 rounded-[2px] border border-beesa-border bg-beesa-surface px-3 text-xs font-semibold text-beesa-ink transition hover:border-beesa-slate-deep hover:bg-beesa-surface-alt disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5 text-beesa-muted" strokeWidth={1.8} />
            <span>Unduh Laporan</span>
          </button>

          <button
            type="button"
            onClick={() => setFreshnessModalOpen(true)}
            title="Lihat detail status pembaruan data"
            className={`inline-flex h-8 items-center gap-1.5 rounded-[2px] px-2.5 text-xs font-semibold transition ${
              isHealthy
                ? 'bg-beesa-ok-soft text-beesa-ok hover:opacity-90'
                : 'bg-beesa-amber-soft text-beesa-amber-hover hover:opacity-90'
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                isHealthy ? 'bg-beesa-ok' : 'bg-beesa-amber'
              }`}
            />
            <span>
              {isHealthy ? 'Terkini' : 'Perlu Sinkronisasi'}:{' '}
              {formatTimestamp(health?.last_loaded_at ?? dashboard?.last_updated_at)}
            </span>
          </button>

          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            title="Muat Ulang"
            aria-label="Muat Ulang"
            className="inline-flex h-8 w-8 items-center justify-center rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-50"
          >
            <RefreshCw
              className={`h-[18px] w-[18px] ${loading ? 'animate-spin' : ''}`}
              strokeWidth={1.8}
            />
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-[2px] border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.6} />
          <span>{error}</span>
        </div>
      )}

      {/* Row 1: 4 Main KPI Cards */}
      <div
        className={`grid gap-px overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-border ${kpiColsClass}`}
      >
        <div className="bg-beesa-surface p-5">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Total Omzet</span>
            <DollarSign className="h-4 w-4 text-beesa-amber" strokeWidth={1.7} />
          </div>
          <p className="mt-3 text-[24px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {loading && !dashboard ? '...' : formatIDR(totalOmzet)}
          </p>
          <p className="mt-2 text-xs text-beesa-muted">
            {kanalFilter === 'ALL'
              ? 'Akumulasi penjualan tervalidasi'
              : `Filter kanal: ${kanalInfo(kanalFilter).label}`}
          </p>
        </div>

        <div className="bg-beesa-surface p-5">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Total Unit</span>
            <Package className="h-4 w-4 text-beesa-slate" strokeWidth={1.7} />
          </div>
          <p className="mt-3 text-[24px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {loading && !dashboard ? '...' : formatNumber(totalUnit)}
          </p>
          <p className="mt-2 text-xs text-beesa-muted">
            Total sajian &amp; perlengkapan terjual
          </p>
        </div>

        <div className="bg-beesa-surface p-5">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Total Transaksi</span>
            <ShoppingCart className="h-4 w-4 text-beesa-teal" strokeWidth={1.7} />
          </div>
          <p className="mt-3 text-[24px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {loading && !dashboard ? '...' : formatNumber(totalTransaksi)}
          </p>
          <p className="mt-2 text-xs text-beesa-muted">
            Transaksi sah lintas kanal &amp; cabang
          </p>
        </div>

        <div className="bg-beesa-surface p-5">
          <div className="flex items-center justify-between text-xs font-bold uppercase tracking-[0.06em] text-beesa-muted">
            <span>Rata-rata (AOV)</span>
            <TrendingUp className="h-4 w-4 text-beesa-ok" strokeWidth={1.7} />
          </div>
          <p className="mt-3 text-[24px] font-semibold leading-none tracking-tight text-beesa-ink tabular-nums">
            {loading && !dashboard ? '...' : formatIDR(Math.round(avgOrderValue))}
          </p>
          <p className="mt-2 text-xs text-beesa-muted">
            Nilai rata-rata per transaksi sah
          </p>
        </div>
      </div>

      {/* Row 2: Channel Trend Chart (2fr) + Channel Contribution Donut (1fr) */}
      <div className={`grid gap-4 ${row2ColsClass}`}>
        <section
          className={`rounded-[2px] border border-beesa-border bg-beesa-surface p-5 ${
            row2ColsClass.includes('grid-cols-3') ? 'col-span-2' : ''
          }`}
        >
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold tracking-tight text-beesa-ink">
                Tren Penjualan per Kanal
              </h2>
              <p className="text-xs text-beesa-muted">
                {channelTrend.length > 0
                  ? 'Arahkan kursor pada titik grafik untuk rincian nilai tiap kanal'
                  : 'Belum ada data tren untuk periode yang dipilih'}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              {(['marketplace', 'toko', 'web'] as const).map((k) => {
                const info = kanalInfo(k);
                return (
                  <span key={k} className="inline-flex items-center gap-1.5 text-beesa-ink">
                    <span
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ backgroundColor: info.color }}
                    />
                    <span>{info.shortLabel}</span>
                  </span>
                );
              })}
            </div>
          </div>

          {channelTrend.length === 0 ? (
            <div className="flex h-52 items-center justify-center rounded-[2px] border border-dashed border-beesa-border bg-beesa-surface-alt/50 text-xs text-beesa-muted">
              Data tren mingguan/harian belum tersedia pada rentang ini.
            </div>
          ) : (
            <div className="relative">
              <svg
                viewBox={`0 0 ${trendW} ${trendH}`}
                className="h-56 w-full select-none"
                role="img"
                aria-label="Grafik tren penjualan per kanal"
              >
                {[0, 0.5, 1].map((tick) => {
                  const val = Math.round(trendMax * tick);
                  const y = yAt(val);
                  return (
                    <g key={tick}>
                      <line
                        x1={padL}
                        y1={y}
                        x2={trendW - padR}
                        y2={y}
                        stroke="#E2E8F0"
                        strokeDasharray="3 3"
                      />
                      <text
                        x={padL - 8}
                        y={y + 4}
                        textAnchor="end"
                        fontSize="11"
                        fill="#475569"
                      >
                        {val === 0
                          ? '0'
                          : val >= 1_000_000
                            ? `${Math.round(val / 1_000_000)}jt`
                            : `${Math.round(val / 1_000)}rb`}
                      </text>
                    </g>
                  );
                })}

                {(['marketplace', 'toko', 'web'] as const).map((kanalKey) => {
                  const dimmed =
                    kanalFilter !== 'ALL' && kanalFilter !== kanalKey;
                  const color = kanalInfo(kanalKey).color;
                  const pts = channelTrend
                    .map((pt, i) => `${xAt(i)},${yAt(pt[kanalKey])}`)
                    .join(' ');
                  return (
                    <g key={kanalKey} opacity={dimmed ? 0.2 : 1}>
                      {channelTrend.length > 1 && (
                        <polyline
                          fill="none"
                          stroke={color}
                          strokeWidth="2.4"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          points={pts}
                        />
                      )}
                      {channelTrend.map((pt, i) => (
                        <circle
                          key={`${kanalKey}-${pt.period_start}`}
                          cx={xAt(i)}
                          cy={yAt(pt[kanalKey])}
                          r={hoveredTrendIdx === i ? 4.5 : 3.2}
                          fill="#FFFFFF"
                          stroke={color}
                          strokeWidth="2"
                        />
                      ))}
                    </g>
                  );
                })}

                {channelTrend.map((pt, i) => {
                  const showLabel =
                    channelTrend.length <= 12 ||
                    i % Math.ceil(channelTrend.length / 8) === 0 ||
                    i === channelTrend.length - 1;
                  return showLabel ? (
                    <text
                      key={`lbl-${pt.period_start}-${i}`}
                      x={xAt(i)}
                      y={trendH - 6}
                      textAnchor="middle"
                      fontSize="11"
                      fill="#475569"
                    >
                      {pt.label}
                    </text>
                  ) : null;
                })}

                {channelTrend.map((pt, i) => {
                  const colW = channelTrend.length > 1 ? stepX : plotW;
                  return (
                    <rect
                      key={`hit-${pt.period_start}-${i}`}
                      x={xAt(i) - colW / 2}
                      y={padT}
                      width={colW}
                      height={plotH}
                      fill="transparent"
                      className="cursor-pointer"
                      onMouseEnter={() => setHoveredTrendIdx(i)}
                      onMouseLeave={() => setHoveredTrendIdx(null)}
                    />
                  );
                })}
              </svg>

              {hoveredTrendIdx !== null && channelTrend[hoveredTrendIdx] && (
                <div className="pointer-events-none absolute right-2 top-2 z-10 rounded-[2px] bg-beesa-slate-deep px-3 py-2 text-xs text-white shadow-lg">
                  <div className="mb-1 font-bold text-amber-300">
                    Periode {channelTrend[hoveredTrendIdx].label}
                  </div>
                  <div>
                    Marketplace:{' '}
                    <strong className="tabular-nums">
                      {formatIDR(channelTrend[hoveredTrendIdx].marketplace)}
                    </strong>
                  </div>
                  <div>
                    Toko:{' '}
                    <strong className="tabular-nums">
                      {formatIDR(channelTrend[hoveredTrendIdx].toko)}
                    </strong>
                  </div>
                  <div>
                    Website:{' '}
                    <strong className="tabular-nums">
                      {formatIDR(channelTrend[hoveredTrendIdx].web)}
                    </strong>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>

        <section className="flex flex-col justify-between rounded-[2px] border border-beesa-border bg-beesa-surface p-5">
          <div>
            <h2 className="text-base font-semibold tracking-tight text-beesa-ink">
              Kontribusi Kanal
            </h2>
            <p className="text-xs text-beesa-muted">
              Klik kanal untuk menyaring seluruh metrik
            </p>
          </div>

          {channelSummary.length === 0 ? (
            <div className="my-6 flex h-36 items-center justify-center rounded-[2px] border border-dashed border-beesa-border bg-beesa-surface-alt/50 text-xs text-beesa-muted">
              Rincian kanal belum tersedia.
            </div>
          ) : (
            <>
              <div className="my-3 flex items-center justify-center">
                <svg viewBox="0 0 150 150" className="h-40 w-40">
                  {channelSummary.map((item) => {
                    const pct =
                      channelTotalOmzet > 0
                        ? (item.total_omzet / channelTotalOmzet) * 100
                        : item.kontribusi_persen;
                    const dash = (pct / 100) * donutCirc;
                    const gap = Math.max(0, donutCirc - dash);
                    const offset = cumulativeDash;
                    cumulativeDash += dash;
                    const dimmed =
                      kanalFilter !== 'ALL' && kanalFilter !== item.kanal;
                    return (
                      <circle
                        key={item.kanal}
                        cx="75"
                        cy="75"
                        r={donutRadius}
                        fill="transparent"
                        stroke={kanalInfo(item.kanal).color}
                        strokeWidth="20"
                        strokeDasharray={`${dash} ${gap}`}
                        strokeDashoffset={-offset}
                        opacity={dimmed ? 0.25 : 1}
                        transform="rotate(-90 75 75)"
                        className="cursor-pointer transition-opacity"
                        onClick={() =>
                          setKanalFilter((prev) =>
                            prev === item.kanal ? 'ALL' : item.kanal
                          )
                        }
                      />
                    );
                  })}
                  <text
                    x="75"
                    y="71"
                    textAnchor="middle"
                    fontSize="11"
                    fill="#475569"
                  >
                    Total
                  </text>
                  <text
                    x="75"
                    y="89"
                    textAnchor="middle"
                    fontSize="12.5"
                    fontWeight="700"
                    fill="#0F172A"
                  >
                    {formatCompactIDR(
                      kanalFilter === 'ALL' ? channelTotalOmzet : totalOmzet
                    )}
                  </text>
                </svg>
              </div>

              <div className="space-y-1.5 text-xs">
                {channelSummary.map((c) => {
                  const info = kanalInfo(c.kanal);
                  const active = kanalFilter === c.kanal;
                  return (
                    <button
                      key={c.kanal}
                      type="button"
                      onClick={() =>
                        setKanalFilter((prev) =>
                          prev === c.kanal ? 'ALL' : c.kanal
                        )
                      }
                      className={`flex w-full items-center justify-between rounded-[2px] border px-2.5 py-1.5 transition ${
                        active
                          ? 'border-beesa-amber bg-beesa-amber-soft/50'
                          : 'border-transparent hover:bg-beesa-surface-alt'
                      }`}
                    >
                      <span className="flex items-center gap-2 font-semibold text-beesa-ink">
                        <span
                          className="h-2.5 w-2.5 rounded-full"
                          style={{ backgroundColor: info.color }}
                        />
                        <span>{info.label}</span>
                      </span>
                      <span className="tabular-nums text-beesa-muted">
                        <strong className="text-beesa-ink">
                          {formatCompactIDR(c.total_omzet)}
                        </strong>{' '}
                        ({c.kontribusi_persen.toFixed(1)}%)
                      </span>
                    </button>
                  );
                })}
              </div>
            </>
          )}
        </section>
      </div>

      {/* Row 3: Branch Distribution (with Performa per Kota Toggle) + Top Products + Stock Alerts & Freshness */}
      <div className={`grid gap-4 ${row3ColsClass}`}>
        {/* Card 1: Distribusi per Cabang */}
        <section className="rounded-[2px] border border-beesa-border bg-beesa-surface p-5">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold tracking-tight text-beesa-ink">
                {branchViewMode === 'bar' ? 'Distribusi per Cabang' : 'Performa per Kota'}
              </h2>
              <p className="text-xs text-beesa-muted">
                Kontribusi cabang Kopibara
              </p>
            </div>
            <button
              type="button"
              onClick={() =>
                setBranchViewMode((prev) => (prev === 'bar' ? 'table' : 'bar'))
              }
              className="rounded-[2px] border border-beesa-border px-2.5 py-1 text-xs font-semibold text-beesa-muted hover:border-beesa-slate-deep hover:text-beesa-ink"
            >
              {branchViewMode === 'bar' ? 'Tabel Kota' : 'Grafik Batang'}
            </button>
          </div>

          {regionalRows.length === 0 ? (
            <p className="py-8 text-center text-xs text-beesa-muted">
              Belum ada data performa cabang.
            </p>
          ) : branchViewMode === 'bar' ? (
            <div className="space-y-3.5">
              {regionalRows.map((row, idx) => {
                const widthPct = Math.max(
                  6,
                  Math.round((row.total_omzet / maxRegionalOmzet) * 100)
                );
                const share =
                  totalOmzet > 0
                    ? ((row.total_omzet / totalOmzet) * 100).toFixed(1)
                    : '0.0';
                const barColor = CHART_COLORS[idx % CHART_COLORS.length];
                return (
                  <div key={row.kota}>
                    <div className="mb-1 flex items-center justify-between text-xs">
                      <span className="font-semibold text-beesa-ink">
                        Kopibara {row.kota}
                      </span>
                      <span className="tabular-nums text-beesa-muted">
                        <strong className="text-beesa-ink">
                          {formatCompactIDR(row.total_omzet)}
                        </strong>{' '}
                        ({share}%)
                      </span>
                    </div>
                    <div className="h-2.5 w-full overflow-hidden rounded-full bg-beesa-surface-alt">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${widthPct}%`, backgroundColor: barColor }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-beesa-surface-alt font-bold uppercase tracking-[0.06em] text-beesa-muted">
                  <tr>
                    <th className="border-b border-beesa-border px-2.5 py-2">Kota</th>
                    <th className="border-b border-beesa-border px-2.5 py-2 text-right">
                      Unit
                    </th>
                    <th className="border-b border-beesa-border px-2.5 py-2 text-right">
                      Omzet
                    </th>
                    <th className="border-b border-beesa-border px-2.5 py-2 text-right">
                      Porsi
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-beesa-border">
                  {regionalRows.map((row) => {
                    const share =
                      totalOmzet > 0
                        ? ((row.total_omzet / totalOmzet) * 100).toFixed(1)
                        : '0.0';
                    return (
                      <tr key={row.kota} className="hover:bg-beesa-surface-alt/60">
                        <td className="px-2.5 py-2 font-semibold text-beesa-ink">
                          {row.kota}
                        </td>
                        <td className="px-2.5 py-2 text-right tabular-nums text-beesa-ink">
                          {formatNumber(row.total_unit)}
                        </td>
                        <td className="px-2.5 py-2 text-right font-semibold tabular-nums text-beesa-ink">
                          {formatIDR(row.total_omzet)}
                        </td>
                        <td className="px-2.5 py-2 text-right tabular-nums text-beesa-muted">
                          {share}%
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Card 2: Produk Terlaris */}
        <section className="rounded-[2px] border border-beesa-border bg-beesa-surface p-5">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold tracking-tight text-beesa-ink">
                Produk Terlaris
              </h2>
              <p className="text-xs text-beesa-muted">
                Menampilkan {visibleProducts.length} dari {productRows.length} produk
              </p>
            </div>
            {productRows.length > 5 && (
              <button
                type="button"
                onClick={() => setShowAllProducts((prev) => !prev)}
                className="rounded-[2px] border border-beesa-border px-2.5 py-1 text-xs font-semibold text-beesa-muted hover:border-beesa-slate-deep hover:text-beesa-ink"
              >
                {showAllProducts
                  ? 'Ringkas (Top 5)'
                  : `Lihat Semua (${productRows.length})`}
              </button>
            )}
          </div>

          {productRows.length === 0 ? (
            <p className="py-8 text-center text-xs text-beesa-muted">
              Belum ada data penjualan produk.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-beesa-surface-alt font-bold uppercase tracking-[0.06em] text-beesa-muted">
                  <tr>
                    <th className="border-b border-beesa-border px-2.5 py-2">Produk</th>
                    <th className="border-b border-beesa-border px-2.5 py-2 text-right">
                      Unit
                    </th>
                    <th className="border-b border-beesa-border px-2.5 py-2 text-right">
                      Omzet
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-beesa-border">
                  {visibleProducts.map((row) => {
                    const share =
                      totalOmzet > 0
                        ? ((row.total_omzet / totalOmzet) * 100).toFixed(1)
                        : '0.0';
                    return (
                      <tr key={row.produk} className="hover:bg-beesa-surface-alt/60">
                        <td className="px-2.5 py-2 font-semibold text-beesa-ink">
                          {row.produk}
                        </td>
                        <td className="px-2.5 py-2 text-right tabular-nums text-beesa-muted">
                          {formatNumber(row.total_unit)}
                        </td>
                        <td className="px-2.5 py-2 text-right font-semibold tabular-nums text-beesa-ink">
                          {formatCompactIDR(row.total_omzet)}{' '}
                          <span className="font-normal text-beesa-muted">
                            ({share}%)
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Card 3: Peringatan Stok & Operasional */}
        <section className="flex flex-col justify-between rounded-[2px] border border-beesa-border bg-beesa-surface p-5">
          <div>
            <div className="mb-4 flex items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold tracking-tight text-beesa-ink">
                  Peringatan Stok &amp; Operasional
                </h2>
                <p className="text-xs text-beesa-muted">
                  Stok menipis (&le; 5 unit) &amp; sinkronisasi pipeline
                </p>
              </div>
              {onNavigate && (
                <button
                  type="button"
                  onClick={() => onNavigate('inventory')}
                  className="rounded-[2px] border border-beesa-border px-2.5 py-1 text-xs font-semibold text-beesa-muted hover:border-beesa-amber hover:text-beesa-amber-hover"
                >
                  Kelola Stok
                </button>
              )}
            </div>

            {lowStockAlerts.length === 0 ? (
              <div className="rounded-[2px] border border-beesa-ok/30 bg-beesa-ok-soft/60 px-3.5 py-3 text-xs text-beesa-ok">
                Semua stok produk cabang berada di atas ambang batas minimum (&gt; 5 unit).
              </div>
            ) : (
              <div className="space-y-2">
                {lowStockAlerts.slice(0, 4).map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-[2px] border border-beesa-amber/40 bg-beesa-amber-soft/60 px-3 py-2.5"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold text-beesa-ink">
                        {item.name} ({item.kota})
                      </div>
                      <div className="text-xs text-beesa-muted">
                        {item.id} &middot; Sisa{' '}
                        <strong className="text-beesa-amber-hover">
                          {item.stock} unit
                        </strong>
                      </div>
                    </div>
                    <span className="inline-flex shrink-0 items-center gap-1 rounded-[2px] bg-beesa-amber px-2 py-0.5 text-xs font-bold uppercase text-white">
                      <AlertTriangle className="h-3 w-3" strokeWidth={2} />
                      Menipis
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="mt-4 flex items-center justify-between gap-2 border-t border-beesa-border pt-3 text-xs">
            <div>
              <div className="flex items-center gap-1.5 font-semibold text-beesa-ink">
                <Activity
                  className={`h-3.5 w-3.5 ${
                    isHealthy ? 'text-beesa-ok' : 'text-beesa-amber'
                  }`}
                  strokeWidth={1.8}
                />
                <span>
                  Sync Airflow:{' '}
                  <span className={isHealthy ? 'text-beesa-ok' : 'text-beesa-amber-hover'}>
                    {isHealthy ? 'Terkini' : 'Perlu Pembaruan'}
                  </span>
                </span>
              </div>
              <div className="mt-0.5 text-beesa-muted">
                {health?.freshness?.length ?? 0} kelompok data &middot; DQ:{' '}
                {health?.dq_status ?? '-'}
              </div>
            </div>

            {health && health.freshness.length > 0 && (
              <button
                type="button"
                onClick={() => setFreshnessModalOpen(true)}
                className="shrink-0 rounded-[2px] border border-beesa-border px-2.5 py-1.5 font-semibold text-beesa-ink hover:border-beesa-slate-deep hover:bg-beesa-surface-alt"
              >
                Detail ({health.freshness.length})
              </button>
            )}
          </div>
        </section>
      </div>

      {/* Preserved 6-Row Freshness Detail Modal */}
      {freshnessModalOpen && health && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-beesa-slate-deep/65 p-4">
          <div className="w-full max-w-2xl overflow-hidden rounded-[2px] border border-beesa-slate bg-beesa-surface shadow-xl">
            <div className="flex items-center justify-between border-b border-beesa-border px-5 py-3.5">
              <div>
                <h3 className="text-base font-semibold tracking-tight text-beesa-ink">
                  Status Pembaruan Ringkasan Data
                </h3>
                <p className="text-xs text-beesa-muted">
                  Pembaruan terakhir:{' '}
                  {formatTimestamp(health.last_loaded_at ?? dashboard?.last_updated_at)}
                </p>
              </div>
              <button
                type="button"
                aria-label="Tutup detail pembaruan"
                onClick={() => setFreshnessModalOpen(false)}
                className="rounded-[2px] p-1.5 text-beesa-muted hover:bg-beesa-surface-alt hover:text-beesa-ink"
              >
                <X className="h-4 w-4" strokeWidth={1.8} />
              </button>
            </div>

            <div className="max-h-[70vh] overflow-auto p-5">
              {health.freshness.length === 0 ? (
                <p className="py-6 text-center text-xs text-beesa-muted">
                  {health.detail || 'Belum ada rincian pembaruan tabel.'}
                </p>
              ) : (
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-beesa-surface-alt font-bold uppercase tracking-[0.06em] text-beesa-muted">
                    <tr>
                      <th className="border-b border-beesa-border px-3 py-2">
                        Kelompok Data
                      </th>
                      <th className="border-b border-beesa-border px-3 py-2">
                        Pembaruan Terakhir
                      </th>
                      <th className="border-b border-beesa-border px-3 py-2 text-right">
                        Catatan
                      </th>
                      <th className="border-b border-beesa-border px-3 py-2 text-right">
                        Umur
                      </th>
                      <th className="border-b border-beesa-border px-3 py-2">
                        Kondisi
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-beesa-border">
                    {health.freshness.map((item) => (
                      <tr key={item.tabel}>
                        <td className="px-3 py-2.5 font-semibold text-beesa-ink">
                          {humanizeSummaryKey(item.tabel)}
                        </td>
                        <td className="px-3 py-2.5 text-beesa-muted">
                          {formatTimestamp(item.last_loaded_at)}
                        </td>
                        <td className="px-3 py-2.5 text-right tabular-nums text-beesa-ink">
                          {formatNumber(item.row_count)}
                        </td>
                        <td className="px-3 py-2.5 text-right tabular-nums text-beesa-muted">
                          {item.age_hours.toFixed(1)} jam / {item.max_age_hours} jam
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`inline-block rounded-[2px] px-2 py-0.5 text-xs font-bold uppercase ${
                              item.within_sla
                                ? 'bg-beesa-ok-soft text-beesa-ok'
                                : 'bg-beesa-amber-soft text-beesa-amber-hover'
                            }`}
                          >
                            {item.within_sla ? 'Terkini' : 'Perlu Pembaruan'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
