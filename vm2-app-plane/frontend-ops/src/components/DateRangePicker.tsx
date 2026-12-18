import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Calendar, ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react';

interface DateRangePickerProps {
  startDate: string;
  endDate: string;
  onChange: (nextStart: string, nextEnd: string) => void;
}

const SHORT_MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'Mei',
  'Jun',
  'Jul',
  'Agu',
  'Sep',
  'Okt',
  'Nov',
  'Des',
];

const FULL_MONTHS = [
  'Januari',
  'Februari',
  'Maret',
  'April',
  'Mei',
  'Juni',
  'Juli',
  'Agustus',
  'September',
  'Oktober',
  'November',
  'Desember',
];

const WEEKDAYS = ['Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min'];

function toIsoLocal(year: number, monthIndex: number, day: number): string {
  return `${year}-${String(monthIndex + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

function parseIsoParts(iso: string): { year: number; month: number; day: number } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return null;
  const year = Number(m[1]);
  const month = Number(m[2]) - 1;
  const day = Number(m[3]);
  if (month < 0 || month > 11 || day < 1 || day > 31) return null;
  return { year, month, day };
}

function formatShortDate(iso: string): string {
  const parts = parseIsoParts(iso);
  if (!parts) return iso;
  return `${String(parts.day).padStart(2, '0')} ${SHORT_MONTHS[parts.month]} ${parts.year}`;
}

function countDaysInclusive(startIso: string, endIso: string): number {
  const s = parseIsoParts(startIso);
  const e = parseIsoParts(endIso);
  if (!s || !e) return 0;
  const startUtc = Date.UTC(s.year, s.month, s.day);
  const endUtc = Date.UTC(e.year, e.month, e.day);
  return Math.max(1, Math.round((endUtc - startUtc) / 86_400_000) + 1);
}

function offsetIsoDaysFromToday(daysBack: number): { start: string; end: string; year: number; month: number } {
  const now = new Date();
  const endDate = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const startDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysBack);
  return {
    start: toIsoLocal(startDate.getFullYear(), startDate.getMonth(), startDate.getDate()),
    end: toIsoLocal(endDate.getFullYear(), endDate.getMonth(), endDate.getDate()),
    year: endDate.getFullYear(),
    month: endDate.getMonth(),
  };
}

/** Single-bar date range selector with inline calendar popup and integrated Reset action. */
export const DateRangePicker: React.FC<DateRangePickerProps> = ({
  startDate,
  endDate,
  onChange,
}) => {
  const anchorParts = parseIsoParts(startDate) || parseIsoParts(endDate);
  const now = new Date();

  const [open, setOpen] = useState(false);
  const [viewYear, setViewYear] = useState(anchorParts?.year ?? now.getFullYear());
  const [viewMonth, setViewMonth] = useState(anchorParts?.month ?? now.getMonth());
  const [draftStart, setDraftStart] = useState(startDate);
  const [draftEnd, setDraftEnd] = useState(endDate);
  const [hoverIso, setHoverIso] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setDraftStart(startDate);
    setDraftEnd(endDate);
  }, [startDate, endDate]);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
        setHoverIso(null);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
        setHoverIso(null);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [open]);

  const handleToggleOpen = () => {
    setOpen((prev) => {
      const next = !prev;
      if (next) {
        const target = parseIsoParts(startDate) || parseIsoParts(endDate);
        if (target) {
          setViewYear(target.year);
          setViewMonth(target.month);
        } else {
          const today = new Date();
          setViewYear(today.getFullYear());
          setViewMonth(today.getMonth());
        }
        setDraftStart(startDate);
        setDraftEnd(endDate);
        setHoverIso(null);
      }
      return next;
    });
  };

  const shiftMonth = (delta: number) => {
    let nextMonth = viewMonth + delta;
    let nextYear = viewYear;
    if (nextMonth < 0) {
      nextMonth = 11;
      nextYear -= 1;
    } else if (nextMonth > 11) {
      nextMonth = 0;
      nextYear += 1;
    }
    setViewMonth(nextMonth);
    setViewYear(nextYear);
  };

  const handlePickDay = (iso: string) => {
    if (!draftStart || (draftStart && draftEnd)) {
      setDraftStart(iso);
      setDraftEnd('');
      setHoverIso(null);
      return;
    }

    const [sortedStart, sortedEnd] =
      iso < draftStart ? [iso, draftStart] : [draftStart, iso];
    setDraftStart(sortedStart);
    setDraftEnd(sortedEnd);
    setHoverIso(null);
    onChange(sortedStart, sortedEnd);
  };

  const handleApplyPreset = (daysInclusive: number) => {
    const range = offsetIsoDaysFromToday(daysInclusive - 1);
    setViewYear(range.year);
    setViewMonth(range.month);
    setDraftStart(range.start);
    setDraftEnd(range.end);
    setHoverIso(null);
    onChange(range.start, range.end);
  };

  const handleReset = () => {
    setDraftStart('');
    setDraftEnd('');
    setHoverIso(null);
    onChange('', '');
  };

  const handleDone = () => {
    if (draftStart && !draftEnd) {
      setDraftEnd(draftStart);
      onChange(draftStart, draftStart);
    }
    setOpen(false);
    setHoverIso(null);
  };

  const { leadingBlanks, days } = useMemo(() => {
    const firstWeekday = new Date(viewYear, viewMonth, 1).getDay();
    const blanks = (firstWeekday + 6) % 7; // Monday-first calendar
    const totalDays = new Date(viewYear, viewMonth + 1, 0).getDate();
    return {
      leadingBlanks: blanks,
      days: Array.from({ length: totalDays }, (_, i) => i + 1),
    };
  }, [viewMonth, viewYear]);

  const yearOptions = useMemo(() => {
    const baseYear = new Date().getFullYear();
    const years = new Set<number>();
    for (let y = baseYear - 5; y <= baseYear + 4; y += 1) {
      years.add(y);
    }
    years.add(viewYear);
    const sParts = parseIsoParts(startDate);
    const eParts = parseIsoParts(endDate);
    if (sParts) years.add(sParts.year);
    if (eParts) years.add(eParts.year);
    return Array.from(years).sort((a, b) => a - b);
  }, [endDate, startDate, viewYear]);

  let rangeStart = draftStart;
  let rangeEnd = draftEnd || (draftStart && hoverIso ? hoverIso : '');
  if (rangeStart && rangeEnd && rangeEnd < rangeStart) {
    [rangeStart, rangeEnd] = [rangeEnd, rangeStart];
  }

  const hasFilter = Boolean(startDate || endDate || draftStart || draftEnd);
  const triggerText =
    startDate && endDate
      ? `${formatShortDate(startDate)} – ${formatShortDate(endDate)}`
      : startDate
        ? formatShortDate(startDate)
        : 'Semua Tanggal';

  const hintText =
    draftStart && draftEnd
      ? `${countDaysInclusive(draftStart, draftEnd)} hari dipilih`
      : draftStart
        ? 'Klik tanggal akhir'
        : 'Klik tanggal awal';

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={handleToggleOpen}
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-label="Pilih rentang tanggal"
        className={`inline-flex h-9 items-center gap-2 rounded-[2px] border bg-beesa-surface px-3 text-xs transition ${
          open
            ? 'border-beesa-amber text-beesa-ink'
            : 'border-beesa-border text-beesa-ink hover:border-beesa-amber'
        }`}
      >
        <Calendar className="h-3.5 w-3.5 shrink-0 text-beesa-amber" strokeWidth={1.8} />
        <span
          className={`tabular-nums ${
            startDate || endDate ? 'font-semibold text-beesa-ink' : 'font-medium text-beesa-muted'
          }`}
        >
          {triggerText}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-beesa-muted transition-transform duration-150 ${
            open ? 'rotate-180' : ''
          }`}
          strokeWidth={1.8}
        />
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Kalender rentang tanggal"
          className="absolute left-0 top-full z-40 mt-1.5 w-[276px] max-w-[calc(100vw-2rem)] overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface shadow-xl sm:left-auto sm:right-0"
        >
          {/* Month & Year Switcher */}
          <div className="space-y-1 border-b border-beesa-border bg-beesa-surface-alt px-2.5 py-2">
            <div className="flex items-center justify-between gap-1">
              <button
                type="button"
                onClick={() => shiftMonth(-1)}
                aria-label="Bulan sebelumnya"
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[2px] text-beesa-muted transition hover:bg-white hover:text-beesa-ink"
              >
                <ChevronLeft className="h-4 w-4" strokeWidth={1.8} />
              </button>

              <div className="flex items-center gap-1">
                <select
                  aria-label="Pilih bulan"
                  value={viewMonth}
                  onChange={(e) => setViewMonth(Number(e.target.value))}
                  className="h-7 cursor-pointer rounded-[2px] border border-beesa-border bg-beesa-surface px-1.5 text-xs font-bold text-beesa-ink transition hover:border-beesa-amber focus:border-beesa-amber focus:outline-none"
                >
                  {FULL_MONTHS.map((name, idx) => (
                    <option key={name} value={idx}>
                      {name}
                    </option>
                  ))}
                </select>

                <select
                  aria-label="Pilih tahun"
                  value={viewYear}
                  onChange={(e) => setViewYear(Number(e.target.value))}
                  className="h-7 cursor-pointer rounded-[2px] border border-beesa-border bg-beesa-surface px-1.5 text-xs font-bold tabular-nums text-beesa-ink transition hover:border-beesa-amber focus:border-beesa-amber focus:outline-none"
                >
                  {yearOptions.map((yr) => (
                    <option key={yr} value={yr}>
                      {yr}
                    </option>
                  ))}
                </select>
              </div>

              <button
                type="button"
                onClick={() => shiftMonth(1)}
                aria-label="Bulan berikutnya"
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[2px] text-beesa-muted transition hover:bg-white hover:text-beesa-ink"
              >
                <ChevronRight className="h-4 w-4" strokeWidth={1.8} />
              </button>
            </div>
            <p className="text-center text-[10.5px] font-medium text-beesa-amber-hover">
              {hintText}
            </p>
          </div>

          {/* Calendar Grid */}
          <div className="p-2.5" onMouseLeave={() => setHoverIso(null)}>
            <div className="mb-1 grid grid-cols-7 gap-0.5 text-center text-[10px] font-semibold text-beesa-muted">
              {WEEKDAYS.map((dayName) => (
                <span key={dayName}>{dayName}</span>
              ))}
            </div>
            <div className="grid grid-cols-7 gap-0.5">
              {Array.from({ length: leadingBlanks }, (_, idx) => (
                <div key={`blank-${idx}`} />
              ))}
              {days.map((day) => {
                const iso = toIsoLocal(viewYear, viewMonth, day);
                const isEdge = iso === rangeStart || iso === rangeEnd;
                const isBetween =
                  Boolean(rangeStart && rangeEnd) && iso > rangeStart && iso < rangeEnd;

                return (
                  <button
                    key={iso}
                    type="button"
                    onClick={() => handlePickDay(iso)}
                    onMouseEnter={() => {
                      if (draftStart && !draftEnd) setHoverIso(iso);
                    }}
                    className={`h-7 w-full rounded-[2px] text-xs tabular-nums transition ${
                      isEdge
                        ? 'bg-beesa-amber font-bold text-white'
                        : isBetween
                          ? 'bg-beesa-amber-soft font-medium text-beesa-ink'
                          : 'text-beesa-ink hover:bg-beesa-amber-soft/70'
                    }`}
                  >
                    {day}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Popup Footer with Quick Presets + Reset Button Inside Popup */}
          <div className="flex items-center justify-between gap-2 border-t border-beesa-border bg-beesa-surface-alt px-2.5 py-2">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => handleApplyPreset(7)}
                title="7 hari terakhir"
                className="rounded-[2px] border border-beesa-border bg-beesa-surface px-2 py-1 text-[10.5px] font-semibold text-beesa-muted transition hover:border-beesa-amber hover:text-beesa-ink"
              >
                7H
              </button>
              <button
                type="button"
                onClick={() => handleApplyPreset(30)}
                title="30 hari terakhir"
                className="rounded-[2px] border border-beesa-border bg-beesa-surface px-2 py-1 text-[10.5px] font-semibold text-beesa-muted transition hover:border-beesa-amber hover:text-beesa-ink"
              >
                30H
              </button>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={!hasFilter}
                onClick={handleReset}
                className="rounded-[2px] border border-beesa-border bg-beesa-surface px-2.5 py-1 text-[11px] font-semibold text-beesa-muted transition hover:border-beesa-slate-deep hover:text-beesa-ink disabled:cursor-not-allowed disabled:opacity-40"
              >
                Reset
              </button>
              <button
                type="button"
                onClick={handleDone}
                className="rounded-[2px] bg-beesa-amber px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-beesa-amber-hover"
              >
                Selesai
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
