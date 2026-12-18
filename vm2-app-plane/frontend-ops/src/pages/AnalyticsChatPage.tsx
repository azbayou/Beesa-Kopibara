import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowUp,
  BarChart2,
  Bot,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  ExternalLink,
  FileText,
  Image,
  Menu,
  Mic,
  Pin,
  Plus,
  RefreshCw,
  Square,
  Trash2,
  Volume2,
  X,
} from 'lucide-react';
import {
  AnalyticsChatResponse,
  AnalyticsQueryStep,
  AnalyticsSessionMessage,
  AnalyticsSessionSummary,
  AnalyticsVoiceResponse,
  ApiRequestError,
  askAnalyticsChat,
  askAnalyticsVoice,
  deleteAnalyticsSession,
  fetchAnalyticsSessionDetail,
  fetchAnalyticsSessions,
  formatDateTime,
  pinAnalyticsSession,
  ScopeContext,
  transcribeAnalyticsVoice,
  UserScopeRole,
} from '../services/api';
import {
  buildThinkingSteps,
  InlineToken,
  parseInlineTokens,
  parseMarkdownBlocks,
} from '../utils/assistantFormat';

interface AnalyticsChatPageProps {
  scopeContext: ScopeContext;
  userName?: string;
  panelWidth?: number;
  onClose?: () => void;
}

interface TransientVoiceAudio {
  mime?: string | null;
  base64: string;
}

type AttachmentKind = 'image' | 'doc' | 'audio';

interface PendingAttachment {
  id: string;
  kind: AttachmentKind;
  file: File;
}

function deriveOptimisticSessionTitle(transcript: string): string {
  const collapsed = transcript.trim().replace(/\s+/g, ' ');
  if (!collapsed) return 'Percakapan Baru';
  if (collapsed.length <= 72) return collapsed;
  return `${collapsed.slice(0, 69).trimEnd()}...`;
}

function getQuickPrompts(role: UserScopeRole): readonly string[] {
  switch (role) {
    case 'operator':
      return [
        'Bagaimana SOP penanganan stok menipis (<= 5 unit) dan notifikasi cabangnya?',
        'Bagaimana alur status pesanan Kopibara dari PAID sampai DELIVERED?',
        'Produk kopi apa yang paling laris minggu ini?',
        'Cek status kualitas dan pembaruan ringkasan penjualan saat ini',
      ];
    case 'supervisor':
      return [
        'Kapan transaksi penjualan masuk antrean PENDING (> 1000) dan siapa yang berhak approve?',
        'Bagaimana aturan anti-duplikasi saat transaksi ditolak (REJECTED)?',
        'Bandingkan omzet semua cabang minggu ini vs minggu lalu',
        'Cek status kualitas dan pembaruan ringkasan penjualan saat ini',
      ];
    case 'regional':
      return [
        'Apa standar pelaporan analitik regional dan ambang zona stabil (-5% s/d +5%)?',
        'Apa saja 5 cabang resmi Kopibara dan aturan umum kerja karyawan?',
        'Kota mana yang omzetnya turun paling besar 2 minggu terakhir?',
        'Bandingkan omzet semua cabang minggu ini vs minggu lalu',
      ];
    case 'executive':
    default:
      return [
        'Bagaimana kebijakan RBAC 4 peran dan akses 5 folder dokumen RAG Kopibara?',
        'Kota mana yang omzetnya turun paling besar 2 minggu terakhir?',
        'Bandingkan omzet semua cabang minggu ini vs minggu lalu',
        'Cek status kualitas dan pembaruan ringkasan penjualan saat ini',
      ];
  }
}

function formatToolLabel(tool?: string): string {
  if (!tool) return '';
  if (tool === 'cari_dokumen_perusahaan') return 'Pencarian Dokumen SOP (RAG)';
  return tool;
}

function sanitizeChartUrl(raw?: string | null): string | null {
  if (!raw || typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (trimmed.startsWith('/') && !trimmed.startsWith('//')) return trimmed;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.toString();
    }
  } catch {
    return null;
  }
  return null;
}

function sanitizeAudioDataUrl(
  base64?: string | null,
  mime?: string | null
): string | null {
  if (!base64 || typeof base64 !== 'string') return null;
  const cleanB64 = base64.replace(/\s+/g, '');
  if (!cleanB64) return null;
  const candidateMime = (mime || 'audio/ogg').split(';')[0].trim().toLowerCase();
  const safeMime = candidateMime.startsWith('audio/') ? candidateMime : 'audio/ogg';
  return `data:${safeMime};base64,${cleanB64}`;
}

function parseQuerySteps(raw: unknown): AnalyticsQueryStep[] {
  if (!raw) return [];
  let parsed: unknown = raw;
  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    if (!trimmed) return [];
    try {
      parsed = JSON.parse(trimmed);
    } catch {
      return [{ tool: 'query', sql: trimmed }];
    }
  }
  if (Array.isArray(parsed)) {
    return parsed.map((item) =>
      item && typeof item === 'object'
        ? (item as AnalyticsQueryStep)
        : { tool: 'query', sql: String(item) }
    );
  }
  if (typeof parsed === 'object' && parsed !== null) {
    return [parsed as AnalyticsQueryStep];
  }
  return [{ tool: 'query', sql: String(parsed) }];
}

function formatDuration(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function statusPillClass(status: string): string {
  const norm = status.trim().toLowerCase();
  if (norm === 'terjawab' || norm === 'dijawab' || norm === 'ok') {
    return 'bg-beesa-ok-soft text-beesa-ok';
  }
  if (norm.includes('gagal') || norm.includes('error') || norm.includes('tolak')) {
    return 'bg-rose-50 text-rose-800';
  }
  return 'bg-beesa-amber-soft text-beesa-amber-hover';
}

function extractFirstName(raw?: string): string {
  const trimmed = (raw || '').trim();
  if (!trimmed) return 'Pengguna';
  if (trimmed.includes('@') && !trimmed.includes(' ')) {
    return trimmed.split('@')[0] || 'Pengguna';
  }
  return trimmed.split(/\s+/)[0] || 'Pengguna';
}

function AttachmentKindIcon({ kind }: { kind: AttachmentKind }) {
  if (kind === 'image') {
    return <Image className="h-3.5 w-3.5 shrink-0 text-beesa-amber-hover" strokeWidth={1.8} />;
  }
  if (kind === 'doc') {
    return <FileText className="h-3.5 w-3.5 shrink-0 text-beesa-amber-hover" strokeWidth={1.8} />;
  }
  return <Volume2 className="h-3.5 w-3.5 shrink-0 text-beesa-amber-hover" strokeWidth={1.8} />;
}

const InlineFormattedText: React.FC<{ tokens: InlineToken[] }> = ({ tokens }) => (
  <>
    {tokens.map((tok, idx) => {
      if (tok.type === 'bold') {
        return (
          <strong key={idx} className="font-semibold text-beesa-ink">
            {tok.text}
          </strong>
        );
      }
      if (tok.type === 'italic') {
        return (
          <em key={idx} className="italic text-beesa-ink">
            {tok.text}
          </em>
        );
      }
      if (tok.type === 'code') {
        return (
          <code
            key={idx}
            className="rounded border border-amber-200/80 bg-amber-50/90 px-1.5 py-0.5 font-mono text-[11.5px] font-medium text-beesa-ink"
          >
            {tok.text}
          </code>
        );
      }
      return <React.Fragment key={idx}>{tok.text}</React.Fragment>;
    })}
  </>
);

const FormattedAssistantMessage: React.FC<{ content: string }> = ({ content }) => {
  const { blocks, sources } = parseMarkdownBlocks(content);

  return (
    <div className="mt-2.5">
      {blocks.length === 0 ? (
        <p className="whitespace-pre-wrap text-[13px] leading-[1.65] text-beesa-ink">
          {content}
        </p>
      ) : (
        <div className="space-y-2.5 text-[13px] leading-[1.65] text-beesa-ink">
          {blocks.map((block, bIdx) => {
            if (block.type === 'heading') {
              return (
                <h4
                  key={bIdx}
                  className="pt-0.5 text-[13.5px] font-bold leading-snug text-beesa-ink"
                >
                  <InlineFormattedText tokens={parseInlineTokens(block.text)} />
                </h4>
              );
            }
            if (block.type === 'hr') {
              return <hr key={bIdx} className="border-beesa-border/80" />;
            }
            if (block.type === 'ul') {
              return (
                <ul key={bIdx} className="space-y-1.5 pl-0.5">
                  {block.items.map((item, iIdx) => (
                    <li key={iIdx} className="flex items-start gap-2">
                      <span
                        aria-hidden="true"
                        className="mt-[8px] h-1.5 w-1.5 shrink-0 rounded-full bg-beesa-amber"
                      />
                      <span className="min-w-0 flex-1">
                        <InlineFormattedText tokens={parseInlineTokens(item)} />
                      </span>
                    </li>
                  ))}
                </ul>
              );
            }
            if (block.type === 'ol') {
              return (
                <ol key={bIdx} className="space-y-1.5 pl-0.5">
                  {block.items.map((item, iIdx) => (
                    <li key={iIdx} className="flex items-start gap-2">
                      <span className="w-4 shrink-0 text-right text-[12px] font-bold tabular-nums text-beesa-amber-hover">
                        {iIdx + 1}.
                      </span>
                      <span className="min-w-0 flex-1">
                        <InlineFormattedText tokens={parseInlineTokens(item)} />
                      </span>
                    </li>
                  ))}
                </ol>
              );
            }
            return (
              <p key={bIdx} className="leading-[1.65]">
                <InlineFormattedText tokens={parseInlineTokens(block.text)} />
              </p>
            );
          })}
        </div>
      )}

      {sources.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-beesa-border/70 pt-2.5">
          <span className="text-[10.5px] font-semibold uppercase tracking-[0.04em] text-beesa-muted">
            Sumber:
          </span>
          {sources.map((src) => (
            <span
              key={src}
              className="inline-flex max-w-full items-center gap-1.5 rounded-md border border-amber-200/80 bg-amber-50/75 px-2 py-0.5 text-[11px] font-medium text-beesa-ink"
              title={src}
            >
              <FileText
                className="h-3 w-3 shrink-0 text-beesa-amber-hover"
                strokeWidth={1.8}
              />
              <span className="truncate">{src}</span>
            </span>
          ))}
        </div>
      )}
    </div>
  );
};

const QueryDipakaiInspector: React.FC<{
  queryDipakai: unknown;
  compact?: boolean;
}> = ({ queryDipakai, compact = false }) => {
  const [open, setOpen] = useState(false);
  const steps = parseQuerySteps(queryDipakai);
  if (steps.length === 0) return null;

  return (
    <div className="mt-2.5 rounded-[2px] border border-beesa-border bg-beesa-surface-alt">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between px-2.5 py-1.5 text-left text-[11px] font-semibold text-beesa-ink hover:bg-beesa-surface"
      >
        <span>Lihat Rincian Query ({steps.length})</span>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5 text-beesa-muted" strokeWidth={1.6} />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 text-beesa-muted" strokeWidth={1.6} />
        )}
      </button>
      {open && (
        <div
          className={`space-y-2 border-t border-beesa-border px-2.5 py-2 ${
            compact ? 'text-[11px]' : 'text-xs'
          }`}
        >
          {steps.map((step, idx) => (
            <div
              key={`${step.tool || 'step'}-${idx}`}
              className="rounded-[2px] border border-beesa-border bg-white p-2"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="inline-block rounded-[2px] bg-beesa-surface-alt px-1.5 py-0.5 text-[10.5px] font-semibold text-beesa-ink">
                  {formatToolLabel(step.tool) || `Langkah ${idx + 1}`}
                </span>
                {step.parameter && Object.keys(step.parameter).length > 0 && (
                  <code className="rounded-[2px] bg-beesa-surface-alt px-1.5 py-0.5 font-mono text-[10.5px] text-beesa-muted">
                    {JSON.stringify(step.parameter)}
                  </code>
                )}
              </div>
              {step.sql !== null &&
                step.sql !== undefined &&
                (typeof step.sql === 'string' ? step.sql.trim() !== '' : true) && (
                  <pre className="mt-2 overflow-x-auto rounded-[2px] bg-beesa-slate-deep p-2 font-mono text-[10.5px] leading-relaxed text-beesa-amber-bright">
                    {typeof step.sql === 'string'
                      ? step.sql
                      : JSON.stringify(step.sql, null, 2)}
                  </pre>
                )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export const AnalyticsChatPage: React.FC<AnalyticsChatPageProps> = ({
  scopeContext,
  userName,
  panelWidth,
  onClose,
}) => {
  const [sessions, setSessions] = useState<AnalyticsSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [activeSessionTitle, setActiveSessionTitle] = useState<string>('Percakapan Baru');
  const [messages, setMessages] = useState<AnalyticsSessionMessage[]>([]);
  const [voiceAudioByMsgId, setVoiceAudioByMsgId] = useState<
    Record<string, TransientVoiceAudio>
  >({});

  const [loadingSessions, setLoadingSessions] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [confirmDeleteActive, setConfirmDeleteActive] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [pinningId, setPinningId] = useState<string | null>(null);
  const [historyDrawerOpen, setHistoryDrawerOpen] = useState(false);

  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [transcribingMsgId, setTranscribingMsgId] = useState<string | null>(null);
  const [thinkingSteps, setThinkingSteps] = useState<string[]>([]);
  const [thinkingStepIdx, setThinkingStepIdx] = useState(0);
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [brokenCharts, setBrokenCharts] = useState<Record<string, boolean>>({});
  const copyTimerRef = useRef<number | null>(null);

  // "+" attachment menu & selected local files
  const [attachMenuOpen, setAttachMenuOpen] = useState(false);
  const [pendingAttachments, setPendingAttachments] = useState<PendingAttachment[]>([]);
  const attachMenuRef = useRef<HTMLDivElement | null>(null);
  const imageInputRef = useRef<HTMLInputElement | null>(null);
  const docInputRef = useRef<HTMLInputElement | null>(null);
  const audioInputRef = useRef<HTMLInputElement | null>(null);

  // Voice recording state
  const [recording, setRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const cancelRecordingRef = useRef(false);
  const startingRecordingRef = useRef(false);
  const mountedRef = useRef(true);
  const timerRef = useRef<number | null>(null);
  const detailReqSeqRef = useRef(0);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const submitVoiceAudioRef = useRef<
    (audioBlobOrFile: Blob | File, label: string) => Promise<boolean>
  >(async () => false);

  // Responsive width tracking
  const panelRootRef = useRef<HTMLDivElement | null>(null);
  const [measuredWidth, setMeasuredWidth] = useState<number>(panelWidth ?? 380);

  useEffect(() => {
    if (typeof panelWidth === 'number') {
      setMeasuredWidth(panelWidth);
    }
  }, [panelWidth]);

  useEffect(() => {
    const el = panelRootRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          setMeasuredWidth(Math.round(entry.contentRect.width));
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!attachMenuOpen) return;
    const handleOutside = (event: MouseEvent) => {
      if (
        attachMenuRef.current &&
        !attachMenuRef.current.contains(event.target as Node)
      ) {
        setAttachMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, [attachMenuOpen]);

  const loadSessionDetail = useCallback(
    async (sessionId: string) => {
      const reqId = ++detailReqSeqRef.current;
      setLoadingDetail(true);
      setError(null);
      try {
        const detail = await fetchAnalyticsSessionDetail(scopeContext, sessionId);
        if (reqId !== detailReqSeqRef.current) return;
        setActiveSessionId(detail.id);
        setActiveSessionTitle(detail.title);
        setMessages(detail.messages);
        setHistoryDrawerOpen(false);
      } catch (err) {
        if (reqId !== detailReqSeqRef.current) return;
        setError(
          err instanceof Error
            ? err.message
            : 'Gagal memuat riwayat sesi percakapan.'
        );
      } finally {
        if (reqId === detailReqSeqRef.current) {
          setLoadingDetail(false);
        }
      }
    },
    [scopeContext]
  );

  const refreshSessions = useCallback(async () => {
    setLoadingSessions(true);
    try {
      const list = await fetchAnalyticsSessions(scopeContext, 30);
      setSessions(list);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Gagal memuat daftar sesi percakapan.'
      );
    } finally {
      setLoadingSessions(false);
    }
  }, [scopeContext]);

  useEffect(() => {
    setConfirmDeleteActive(false);
  }, [activeSessionId]);

  useEffect(() => {
    void refreshSessions();
  }, [refreshSessions]);

  useEffect(() => {
    if (!asking || thinkingSteps.length <= 1) return;
    const intervalId = window.setInterval(() => {
      setThinkingStepIdx((prev) =>
        prev < thinkingSteps.length - 1 ? prev + 1 : prev
      );
    }, 1300);
    return () => window.clearInterval(intervalId);
  }, [asking, thinkingSteps]);

  useEffect(() => {
    if (messages.length > 0 || asking) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [messages.length, asking, thinkingStepIdx]);

  const cleanupRecordingResources = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((track) => track.stop());
      mediaStreamRef.current = null;
    }
    mediaRecorderRef.current = null;
    setRecording(false);
    setRecordingSeconds(0);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
        copyTimerRef.current = null;
      }
      cancelRecordingRef.current = true;
      startingRecordingRef.current = false;
      if (
        mediaRecorderRef.current &&
        mediaRecorderRef.current.state !== 'inactive'
      ) {
        mediaRecorderRef.current.stop();
      }
      cleanupRecordingResources();
    };
  }, [cleanupRecordingResources]);

  const handleNewSession = () => {
    detailReqSeqRef.current += 1;
    setActiveSessionId(null);
    setActiveSessionTitle('Percakapan Baru');
    setMessages([]);
    setTranscribingMsgId(null);
    setConfirmDeleteId(null);
    setError(null);
    setHistoryDrawerOpen(false);
    setPendingAttachments([]);
    setAttachMenuOpen(false);
  };

  const handleTogglePin = async (ses: AnalyticsSessionSummary) => {
    if (pinningId) return;
    setPinningId(ses.id);
    setError(null);
    const nextPinned = !Boolean(ses.is_pinned);
    try {
      const updated = await pinAnalyticsSession(scopeContext, ses.id, nextPinned);
      setSessions((prev) => {
        const mapped = prev.map((item) =>
          item.id === ses.id ? { ...item, is_pinned: updated.is_pinned } : item
        );
        return [...mapped].sort((a, b) => {
          const pinDiff = Number(Boolean(b.is_pinned)) - Number(Boolean(a.is_pinned));
          if (pinDiff !== 0) return pinDiff;
          return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
        });
      });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Gagal menyematkan riwayat percakapan.'
      );
    } finally {
      setPinningId(null);
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    if (deletingId) return;
    setDeletingId(sessionId);
    setError(null);
    try {
      await deleteAnalyticsSession(scopeContext, sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      setConfirmDeleteId(null);
      if (activeSessionId === sessionId) {
        setActiveSessionId(null);
        setActiveSessionTitle('Percakapan Baru');
        setMessages([]);
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Gagal menghapus sesi percakapan.'
      );
    } finally {
      setDeletingId(null);
    }
  };

  const handleCopyMessage = async (msgId: string, content: string) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(content);
      }
      setCopiedMsgId(msgId);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => {
        setCopiedMsgId((prev) => (prev === msgId ? null : prev));
      }, 1600);
    } catch {
      // Clipboard API restricted; ignore quietly
    }
  };

  const submitTextQuestion = async (rawText: string) => {
    const clean = rawText.trim();
    if (!clean || asking) return;

    const tempUserId = `temp-u-${Date.now()}`;
    const optimisticCreatedAt = new Date().toISOString();
    setQuestion('');
    setThinkingSteps(buildThinkingSteps(clean, 'text'));
    setThinkingStepIdx(0);
    setAsking(true);
    setError(null);
    setMessages((prev) => [
      ...prev,
      {
        id: tempUserId,
        role: 'user',
        mode: 'text',
        content: clean,
        created_at: optimisticCreatedAt,
      },
    ]);

    try {
      const targetSessionId = activeSessionId ?? 'new';
      const res = await askAnalyticsChat(scopeContext, clean, targetSessionId);

      const resolvedSid = res.session_id || activeSessionId;
      if (resolvedSid) {
        setActiveSessionId(resolvedSid);
        if (res.session_title) setActiveSessionTitle(res.session_title);
        const detail = await fetchAnalyticsSessionDetail(scopeContext, resolvedSid);
        setMessages(detail.messages);
        setActiveSessionTitle(detail.title);
      } else {
        const nowIso = new Date().toISOString();
        setMessages((prev) => [
          ...prev.filter((m) => m.id !== tempUserId),
          {
            id: `u-${Date.now()}`,
            role: 'user',
            mode: 'text',
            content: clean,
            created_at: optimisticCreatedAt,
          },
          {
            id: `a-${Date.now() + 1}`,
            role: 'assistant',
            mode: 'text',
            content: res.jawaban || 'Tidak ada jawaban dari Bee Assistant.',
            status: res.status,
            periode: res.periode,
            chart_url: res.chart_url,
            query_dipakai: res.query_dipakai,
            created_at: nowIso,
          },
        ]);
      }
      void refreshSessions();
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== tempUserId));
      setQuestion(clean);
      setError(
        err instanceof Error
          ? err.message
          : 'Gagal menghubungi Bee Assistant.'
      );
    } finally {
      setAsking(false);
      setThinkingSteps([]);
      setThinkingStepIdx(0);
    }
  };

  const submitVoiceAudio = async (
    audioBlobOrFile: Blob | File,
    label: string
  ): Promise<boolean> => {
    if (asking) return false;
    if (audioBlobOrFile.size === 0) {
      setError('Rekaman atau berkas suara kosong.');
      return false;
    }

    const tempVoiceId = `temp-vu-${Date.now()}`;
    const optimisticCreatedAt = new Date().toISOString();
    setTranscribingMsgId(tempVoiceId);
    setThinkingSteps(['Mentranskripsi rekaman suara']);
    setThinkingStepIdx(0);
    setAsking(true);
    setError(null);
    setMessages((prev) => [
      ...prev,
      {
        id: tempVoiceId,
        role: 'user',
        mode: 'voice',
        content: 'Mentranskripsi suara...',
        created_at: optimisticCreatedAt,
      },
    ]);

    const applyVoiceResult = async (
      res: AnalyticsChatResponse | AnalyticsVoiceResponse,
      resolvedTranscript: string
    ) => {
      const resolvedSid = res.session_id || activeSessionId;
      let latestAssistantMsgId: string | null = null;
      if (resolvedSid) {
        setActiveSessionId(resolvedSid);
        const detail = await fetchAnalyticsSessionDetail(scopeContext, resolvedSid);
        setMessages(detail.messages);
        setActiveSessionTitle(detail.title);
        const lastMsg = detail.messages[detail.messages.length - 1];
        if (lastMsg?.role === 'assistant') {
          latestAssistantMsgId = lastMsg.id;
        }
      } else {
        const nowIso = new Date().toISOString();
        latestAssistantMsgId = `va-${Date.now() + 1}`;
        setMessages((prev) => [
          ...prev.filter((m) => m.id !== tempVoiceId),
          {
            id: `vu-${Date.now()}`,
            role: 'user',
            mode: 'voice',
            content: resolvedTranscript,
            created_at: optimisticCreatedAt,
          },
          {
            id: latestAssistantMsgId!,
            role: 'assistant',
            mode: 'voice',
            content: res.jawaban || 'Tidak ada jawaban suara dari Bee Assistant.',
            status: res.status,
            periode: res.periode,
            chart_url: res.chart_url,
            query_dipakai: res.query_dipakai,
            created_at: nowIso,
          },
        ]);
      }

      if (latestAssistantMsgId && res.audio_base64) {
        setVoiceAudioByMsgId((prev) => ({
          ...prev,
          [latestAssistantMsgId!]: {
            mime: res.audio_mime,
            base64: res.audio_base64!,
          },
        }));
      }
    };

    try {
      const targetSessionId = activeSessionId ?? 'new';
      let transcript = '';
      let fallbackToLegacyVoice = false;

      try {
        const sttRes = await transcribeAnalyticsVoice(scopeContext, audioBlobOrFile);
        transcript = String(sttRes.text || '').trim();
      } catch (sttErr) {
        if (sttErr instanceof ApiRequestError && sttErr.status === 503) {
          fallbackToLegacyVoice = true;
        } else {
          throw sttErr;
        }
      }

      if (fallbackToLegacyVoice) {
        setTranscribingMsgId(null);
        setThinkingSteps(buildThinkingSteps(label, 'voice'));
        setThinkingStepIdx(0);
        const legacyRes = await askAnalyticsVoice(
          scopeContext,
          audioBlobOrFile,
          targetSessionId
        );
        await applyVoiceResult(
          legacyRes,
          String(legacyRes.pertanyaan_terbaca || '').trim() || label
        );
        void refreshSessions();
        return true;
      }

      if (transcript.length < 2) {
        setMessages((prev) => prev.filter((m) => m.id !== tempVoiceId));
        setError(
          'Suara tidak terdengar jelas atau terlalu singkat. Coba rekam ulang lebih dekat ke mikrofon.'
        );
        return false;
      }

      setMessages((prev) =>
        prev.map((m) => (m.id === tempVoiceId ? { ...m, content: transcript } : m))
      );
      setTranscribingMsgId(null);
      if (!activeSessionId) {
        setActiveSessionTitle(deriveOptimisticSessionTitle(transcript));
      }
      setThinkingSteps([
        ...buildThinkingSteps(transcript, 'text'),
        'Menyiapkan balasan audio',
      ]);
      setThinkingStepIdx(0);

      try {
        const chatRes = await askAnalyticsChat(
          scopeContext,
          transcript,
          targetSessionId,
          { mode: 'voice', includeAudio: true }
        );
        await applyVoiceResult(chatRes, transcript);
      } catch (chatErr) {
        setQuestion(transcript);
        if (!activeSessionId) {
          setActiveSessionTitle('Percakapan Baru');
        }
        throw chatErr;
      }

      void refreshSessions();
      return true;
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== tempVoiceId));
      setError(
        err instanceof Error
          ? err.message
          : 'Gagal memproses audio di Bee Assistant.'
      );
      return false;
    } finally {
      setTranscribingMsgId(null);
      setAsking(false);
      setThinkingSteps([]);
      setThinkingStepIdx(0);
    }
  };
  submitVoiceAudioRef.current = submitVoiceAudio;

  const handleStartRecording = async () => {
    if (startingRecordingRef.current || recording || asking) return;
    setError(null);
    setAttachMenuOpen(false);
    if (
      typeof MediaRecorder === 'undefined' ||
      !navigator.mediaDevices?.getUserMedia
    ) {
      setError(
        'Browser ini tidak mendukung perekaman mikrofon. Gunakan tombol + > Audio untuk mengunggah berkas (.ogg/.wav/.mp3/.webm).'
      );
      return;
    }

    startingRecordingRef.current = true;
    cancelRecordingRef.current = false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mountedRef.current || cancelRecordingRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        startingRecordingRef.current = false;
        return;
      }

      const preferredTypes = [
        'audio/ogg;codecs=opus',
        'audio/webm;codecs=opus',
        'audio/webm',
        'audio/ogg',
      ];
      const mimeType =
        preferredTypes.find((type) => MediaRecorder.isTypeSupported(type)) || '';
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      chunksRef.current = [];
      mediaStreamRef.current = stream;
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onerror = () => {
        chunksRef.current = [];
        cleanupRecordingResources();
        if (mountedRef.current) {
          setError('Terjadi kesalahan saat merekam audio mikrofon.');
        }
      };

      recorder.onstop = () => {
        const wasCancelled = cancelRecordingRef.current;
        const resolvedType = recorder.mimeType || mimeType || 'audio/webm';
        const blob = new Blob(chunksRef.current, { type: resolvedType });
        chunksRef.current = [];
        cleanupRecordingResources();

        if (!wasCancelled && mountedRef.current && blob.size > 0) {
          const ext = resolvedType.includes('ogg') ? 'ogg' : 'webm';
          const file = new File([blob], `mic-query.${ext}`, {
            type: resolvedType,
          });
          void submitVoiceAudioRef.current(file, 'Pertanyaan Suara (Mikrofon)');
        }
      };

      recorder.start();
      startingRecordingRef.current = false;
      setRecording(true);
      setRecordingSeconds(0);
      timerRef.current = window.setInterval(() => {
        setRecordingSeconds((sec) => sec + 1);
      }, 1000);
    } catch (err) {
      startingRecordingRef.current = false;
      cleanupRecordingResources();
      if (mountedRef.current) {
        setError(
          err instanceof Error
            ? `Izin mikrofon ditolak atau perangkat audio tidak tersedia: ${err.message}`
            : 'Gagal mengakses mikrofon browser.'
        );
      }
    }
  };

  const handleStopAndSendRecording = () => {
    cancelRecordingRef.current = false;
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state !== 'inactive'
    ) {
      mediaRecorderRef.current.stop();
    }
  };

  const handleCancelRecording = () => {
    cancelRecordingRef.current = true;
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state !== 'inactive'
    ) {
      mediaRecorderRef.current.stop();
    } else {
      cleanupRecordingResources();
    }
  };

  const handleAddAttachmentFile = (
    kind: AttachmentKind,
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    setAttachMenuOpen(false);
    if (!file) return;
    setError(null);
    setPendingAttachments((prev) => [
      ...prev,
      {
        id: `${kind}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        kind,
        file,
      },
    ]);
  };

  const handleRemoveAttachment = (id: string) => {
    setPendingAttachments((prev) => prev.filter((item) => item.id !== id));
    setError(null);
  };

  const handleComposerSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (asking || recording) return;

    const hasImageOrDoc = pendingAttachments.some(
      (att) => att.kind === 'image' || att.kind === 'doc'
    );
    if (hasImageOrDoc) {
      setError(
        'Lampiran gambar dan dokumen belum terhubung ke alur analisis otomatis (saat ini mendukung teks & audio). Hapus lampiran gambar/dokumen untuk mengirim pertanyaan teks, atau unggah berkas audio.'
      );
      return;
    }

    const audioAttachment = pendingAttachments.find((att) => att.kind === 'audio');
    if (audioAttachment) {
      const ok = await submitVoiceAudio(
        audioAttachment.file,
        `Audio: ${audioAttachment.file.name}`
      );
      if (ok) {
        setPendingAttachments([]);
        setQuestion('');
      }
      return;
    }

    if (question.trim().length >= 2) {
      await submitTextQuestion(question);
    } else if (question.trim().length > 0) {
      setError('Pertanyaan minimal 2 karakter.');
    }
  };

  const handleTextareaKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void handleComposerSubmit();
    }
  };

  const isWide = measuredWidth >= 480;
  const firstName = extractFirstName(userName);
  const inConversation = activeSessionId !== null || messages.length > 0 || asking;
  const showEmptyLanding = !inConversation && !loadingDetail;
  const pinnedSessions = sessions.filter((s) => Boolean(s.is_pinned));
  const recentSessions = sessions.filter((s) => !s.is_pinned);
  const canSend = question.trim().length > 0 || pendingAttachments.length > 0;

  const renderHistoryRow = (ses: AnalyticsSessionSummary) => {
    const isActive = activeSessionId === ses.id;
    const isConfirming = confirmDeleteId === ses.id;
    const isPinned = Boolean(ses.is_pinned);

    return (
      <div
        key={ses.id}
        className={`px-3 py-2.5 transition ${
          isActive
            ? 'border-l-[3px] border-l-beesa-amber bg-beesa-amber-soft/55 font-semibold text-beesa-ink'
            : 'text-beesa-ink hover:bg-beesa-amber-soft/35'
        }`}
      >
        <div className="flex items-start justify-between gap-1.5">
          <button
            type="button"
            disabled={asking || recording}
            onClick={() => void loadSessionDetail(ses.id)}
            className="min-w-0 flex-1 text-left"
          >
            <p className={`truncate text-xs ${isActive ? 'font-semibold' : 'font-medium'}`}>
              {ses.title}
            </p>
            <p className="mt-0.5 text-[10.5px] font-normal text-beesa-muted">
              <span className="tabular-nums">{ses.message_count}</span> pesan ·{' '}
              {formatDateTime(ses.updated_at)}
            </p>
          </button>

          {!isConfirming ? (
            <div className="flex shrink-0 items-center gap-0.5">
              <button
                type="button"
                disabled={asking || recording || pinningId === ses.id}
                onClick={() => void handleTogglePin(ses)}
                aria-label={isPinned ? 'Lepas sematan' : 'Sematkan riwayat'}
                title={isPinned ? 'Lepas sematan' : 'Sematkan riwayat'}
                className={`rounded-[2px] p-1 transition disabled:opacity-40 ${
                  isPinned
                    ? 'text-beesa-amber'
                    : 'text-beesa-muted hover:text-beesa-amber'
                }`}
              >
                <Pin
                  className="h-3.5 w-3.5"
                  strokeWidth={1.8}
                  fill={isPinned ? 'currentColor' : 'none'}
                />
              </button>
              <button
                type="button"
                disabled={asking || recording || deletingId === ses.id}
                onClick={() => setConfirmDeleteId(ses.id)}
                aria-label="Hapus riwayat"
                title="Hapus riwayat"
                className="rounded-[2px] p-1 text-beesa-muted transition hover:bg-rose-50 hover:text-rose-700 disabled:opacity-40"
              >
                <Trash2 className="h-3.5 w-3.5" strokeWidth={1.8} />
              </button>
            </div>
          ) : (
            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                disabled={deletingId === ses.id}
                onClick={() => void handleDeleteSession(ses.id)}
                className="rounded-[2px] bg-rose-700 px-2 py-0.5 text-[10.5px] font-semibold text-white hover:bg-rose-800"
              >
                Hapus
              </button>
              <button
                type="button"
                onClick={() => setConfirmDeleteId(null)}
                className="rounded-[2px] border border-beesa-border bg-white px-1.5 py-0.5 text-[10.5px] font-medium text-beesa-muted"
              >
                Batal
              </button>
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <div
      ref={panelRootRef}
      className="relative flex h-full min-h-0 flex-col bg-[#FFFDF9] text-beesa-ink"
    >
      {/* Top Bar: Hamburger + Bee Assistant (+ active subtitle) + Close Window X */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-amber-200/80 bg-beesa-amber-soft/45 px-3 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            onClick={() => setHistoryDrawerOpen((prev) => !prev)}
            aria-label="Riwayat Chat"
            title="Riwayat Chat"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[2px] text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover"
          >
            <Menu className="h-4 w-4" strokeWidth={2} />
          </button>

          <div className="min-w-0 leading-tight">
            <span className="block truncate text-[13px] font-semibold text-beesa-ink">
              Bee Assistant
            </span>
            {inConversation && (
              <span className="block truncate text-[11px] font-normal text-beesa-muted">
                {activeSessionTitle}
              </span>
            )}
          </div>
        </div>

        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Tutup Bee Assistant"
            title="Tutup Bee Assistant"
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[2px] text-beesa-muted transition hover:bg-beesa-amber-soft/80 hover:text-beesa-ink"
          >
            <X className="h-4 w-4" strokeWidth={2} />
          </button>
        )}
      </div>

      {/* Delete active chat (Trash icon only) at top-right below header */}
      {inConversation && (
        <div className="flex shrink-0 items-center justify-end gap-1.5 border-b border-amber-200/50 bg-white/85 px-3 py-1">
          {!confirmDeleteActive || !activeSessionId ? (
            <button
              type="button"
              disabled={asking || (Boolean(activeSessionId) && deletingId === activeSessionId)}
              onClick={() => {
                if (activeSessionId) {
                  setConfirmDeleteActive(true);
                } else {
                  handleNewSession();
                }
              }}
              aria-label="Hapus chat ini"
              title="Hapus chat ini"
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[2px] text-beesa-muted transition hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" strokeWidth={1.8} />
            </button>
          ) : (
            <div className="flex items-center gap-1.5 py-0.5">
              <span className="text-[11px] font-medium text-rose-700">
                Hapus chat ini?
              </span>
              <button
                type="button"
                disabled={deletingId === activeSessionId}
                onClick={() => {
                  setConfirmDeleteActive(false);
                  void handleDeleteSession(activeSessionId);
                }}
                className="rounded-[2px] bg-rose-700 px-2 py-0.5 text-[10.5px] font-semibold text-white hover:bg-rose-800 disabled:opacity-50"
              >
                Hapus
              </button>
              <button
                type="button"
                onClick={() => setConfirmDeleteActive(false)}
                className="rounded-[2px] border border-beesa-border bg-white px-2 py-0.5 text-[10.5px] font-medium text-beesa-muted hover:text-beesa-ink"
              >
                Batal
              </button>
            </div>
          )}
        </div>
      )}

      {/* Dismissible Inline Alert */}
      {error && (
        <div
          role="alert"
          className="mx-3 mt-2.5 flex items-start gap-2 rounded-[2px] border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" strokeWidth={1.6} />
          <div className="flex-1 leading-snug">{error}</div>
          <button
            type="button"
            onClick={() => setError(null)}
            aria-label="Tutup pesan kesalahan"
            className="text-rose-600 hover:text-rose-800"
          >
            <X className="h-4 w-4" strokeWidth={1.6} />
          </button>
        </div>
      )}

      {/* Main Content Area: Either Wireframe Hero + Quick Prompts OR Active Chat Thread */}
      {showEmptyLanding ? (
        <div className="flex min-h-0 flex-1 flex-col justify-between overflow-y-auto px-4 pb-3 pt-5">
          {/* Bare Beesa Logo (No Circular Frame, 50% width capped at 190px) + Greeting */}
          <div className="flex flex-1 flex-col items-center justify-center py-3 text-center">
            <img
              src="/beesa/logo.webp"
              alt="Bee Assistant"
              className="mb-3 h-auto w-1/2 max-w-[190px] object-contain"
            />
            <h2
              className={`${
                isWide ? 'text-[26px]' : 'text-[22px]'
              } font-bold leading-tight tracking-tight text-beesa-ink`}
            >
              Halo, <span className="text-beesa-amber">{firstName}!</span>
            </h2>
            <p
              className={`mt-1 ${
                isWide ? 'text-[15px]' : 'text-[14px]'
              } font-semibold text-beesa-muted`}
            >
              Ada yang bisa dibantu?
            </p>
          </div>

          {/* Relevant Quick Prompts Directly Above Composer */}
          <div className={`mx-auto w-full pt-2 ${isWide ? 'max-w-[600px]' : ''}`}>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[10.5px] font-bold uppercase tracking-[0.06em] text-beesa-muted">
                Pertanyaan Cepat
              </span>
            </div>
            <div className={`grid gap-1.5 ${isWide ? 'grid-cols-2' : 'grid-cols-1'}`}>
              {getQuickPrompts(scopeContext.scope).map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={asking || recording}
                  onClick={() => void submitTextQuestion(prompt)}
                  className="rounded-xl border border-beesa-border border-l-[3px] border-l-beesa-amber bg-white px-3 py-2 text-left text-xs font-medium leading-snug text-beesa-ink transition hover:border-beesa-amber hover:bg-beesa-amber-soft/45 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto px-3.5 py-3.5">
          <div
            className={`mx-auto w-full space-y-3 ${isWide ? 'max-w-[600px]' : ''}`}
          >
            {loadingDetail ? (
              <div className="py-12 text-center text-xs text-beesa-muted">
                Memuat percakapan...
              </div>
            ) : messages.length === 0 ? (
              <div className="rounded-xl border border-amber-200/80 bg-white p-3.5 text-xs text-beesa-muted">
                Sesi kosong. Ketik pertanyaan atau pilih saran dari Chat Baru.
              </div>
            ) : (
              messages.map((msg) => {
                if (msg.role === 'user') {
                  const isTranscribing = msg.id === transcribingMsgId;
                  return (
                    <div key={msg.id} className="flex justify-end">
                      <div className="max-w-[88%] rounded-xl border border-beesa-amber-hover bg-beesa-amber px-3.5 py-2.5 text-white">
                        <div className="mb-1 flex items-center justify-between gap-2 text-[10px] text-amber-100">
                          <span className="inline-flex items-center gap-1 font-semibold uppercase tracking-[0.04em]">
                            {msg.mode === 'voice' && (
                              <Mic className="h-3 w-3" strokeWidth={1.8} />
                            )}
                            {msg.mode === 'voice' ? 'Anda · Suara' : 'Anda'}
                          </span>
                          <span>{formatDateTime(msg.created_at)}</span>
                        </div>
                        {isTranscribing ? (
                          <p className="inline-flex items-center gap-1.5 text-[13px] italic leading-relaxed text-amber-50">
                            <RefreshCw className="h-3.5 w-3.5 shrink-0 animate-spin" strokeWidth={2} />
                            <span>Mentranskripsi suara...</span>
                          </p>
                        ) : (
                          <p className="whitespace-pre-wrap text-[13px] leading-relaxed">
                            {msg.content}
                          </p>
                        )}
                      </div>
                    </div>
                  );
                }

                const safeChartUrl = sanitizeChartUrl(msg.chart_url);
                const voiceAudio = voiceAudioByMsgId[msg.id];
                const audioSrc = voiceAudio
                  ? sanitizeAudioDataUrl(voiceAudio.base64, voiceAudio.mime)
                  : null;
                const isCopied = copiedMsgId === msg.id;

                return (
                  <div key={msg.id} className="flex justify-start">
                    <div className="w-full max-w-[95%] rounded-xl border border-amber-200/80 bg-white p-3.5 text-beesa-ink">
                      <div className="flex flex-wrap items-center justify-between gap-1.5 border-b border-beesa-border pb-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.04em] text-beesa-ink">
                            <Bot className="h-3 w-3 text-beesa-amber" strokeWidth={1.7} />
                            Bee Assistant
                          </span>
                          {msg.status && (
                            <span
                              className={`rounded-[2px] px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.04em] ${statusPillClass(
                                msg.status
                              )}`}
                            >
                              {msg.status}
                            </span>
                          )}
                          {msg.periode && (
                            <span className="text-[10.5px] font-medium text-beesa-muted">
                              {msg.periode}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          <span className="text-[10.5px] text-beesa-muted">
                            {formatDateTime(msg.created_at)}
                          </span>
                          <button
                            type="button"
                            onClick={() => void handleCopyMessage(msg.id, msg.content)}
                            title={isCopied ? 'Tersalin' : 'Salin jawaban'}
                            aria-label={isCopied ? 'Jawaban tersalin' : 'Salin jawaban'}
                            className="inline-flex h-6 w-6 items-center justify-center rounded-[2px] text-beesa-muted transition hover:bg-beesa-amber-soft/60 hover:text-beesa-amber-hover"
                          >
                            {isCopied ? (
                              <Check className="h-3.5 w-3.5 text-emerald-600" strokeWidth={2} />
                            ) : (
                              <Copy className="h-3.5 w-3.5" strokeWidth={1.7} />
                            )}
                          </button>
                        </div>
                      </div>

                      <FormattedAssistantMessage content={msg.content} />

                      {audioSrc && (
                        <div className="mt-2.5 rounded-[2px] border border-beesa-border bg-beesa-surface-alt p-2.5">
                          <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold text-beesa-ink">
                            <Volume2 className="h-3.5 w-3.5 text-beesa-amber" strokeWidth={1.6} />
                            <span>Balasan Audio Asisten</span>
                          </div>
                          <audio controls src={audioSrc} className="w-full" />
                        </div>
                      )}

                      {safeChartUrl && (
                        <div className="mt-2.5 rounded-[2px] border border-beesa-border bg-beesa-surface-alt p-2.5">
                          <div className="mb-2 flex items-center justify-between gap-2">
                            <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-beesa-ink">
                              <BarChart2 className="h-3.5 w-3.5 text-beesa-amber" strokeWidth={1.6} />
                              <span>Visualisasi Grafik</span>
                            </span>
                            <a
                              href={safeChartUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-[11px] font-semibold text-beesa-amber-hover hover:underline"
                            >
                              <span>Buka Grafik</span>
                              <ExternalLink className="h-3 w-3" strokeWidth={1.6} />
                            </a>
                          </div>
                          {!brokenCharts[msg.id] ? (
                            <img
                              src={safeChartUrl}
                              alt="Visualisasi Grafik Penjualan"
                              onError={() =>
                                setBrokenCharts((prev) => ({
                                  ...prev,
                                  [msg.id]: true,
                                }))
                              }
                              className="max-h-64 w-full rounded-[2px] border border-beesa-border bg-white object-contain"
                            />
                          ) : (
                            <p className="text-[11px] text-beesa-muted">
                              Preview grafik tidak dapat dimuat langsung, gunakan tautan{' '}
                              <span className="font-semibold">Buka Grafik</span> di atas.
                            </p>
                          )}
                        </div>
                      )}

                      <QueryDipakaiInspector queryDipakai={msg.query_dipakai} compact />
                    </div>
                  </div>
                );
              })
            )}

            {asking && (
              <div className="flex justify-start" aria-live="polite">
                <div className="w-full max-w-[95%] rounded-xl border border-amber-200/80 bg-white p-3.5 text-beesa-ink">
                  <div className="mb-2.5 flex items-center justify-between gap-2 border-b border-beesa-border pb-2">
                    <span className="inline-flex items-center gap-1 rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.04em] text-beesa-ink">
                      <Bot className="h-3 w-3 text-beesa-amber" strokeWidth={1.7} />
                      Bee Assistant
                    </span>
                    <span className="text-[10.5px] font-medium text-beesa-amber-hover">
                      Memproses...
                    </span>
                  </div>
                  <div className="flex items-center gap-2 text-[13px] font-medium text-beesa-ink">
                    <RefreshCw
                      className="h-3.5 w-3.5 shrink-0 animate-spin text-beesa-amber"
                      strokeWidth={2}
                    />
                    <span className="animate-pulse">
                      {thinkingSteps[thinkingStepIdx] || 'Memproses permintaan'}...
                    </span>
                  </div>
                  {thinkingStepIdx > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-x-3 gap-y-1 border-t border-beesa-border/60 pt-2">
                      {thinkingSteps.slice(0, thinkingStepIdx).map((step) => (
                        <span
                          key={step}
                          className="inline-flex items-center gap-1 text-[11px] text-beesa-muted"
                        >
                          <Check
                            className="h-3 w-3 shrink-0 text-emerald-600"
                            strokeWidth={2.2}
                          />
                          <span>{step}</span>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
        </div>
      )}

      {/* Pinned Wireframe Composer Box */}
      <div className="shrink-0 px-3.5 pb-3.5 pt-1">
        <div className={`mx-auto w-full ${isWide ? 'max-w-[600px]' : ''}`}>
          {/* Hidden File Inputs for "+" Attachment Menu */}
          <input
            ref={imageInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/*"
            onChange={(e) => handleAddAttachmentFile('image', e)}
            className="hidden"
            aria-label="Pilih lampiran gambar"
          />
          <input
            ref={docInputRef}
            type="file"
            accept=".pdf,.csv,.xlsx,.xls,.doc,.docx,.txt"
            onChange={(e) => handleAddAttachmentFile('doc', e)}
            className="hidden"
            aria-label="Pilih lampiran dokumen"
          />
          <input
            ref={audioInputRef}
            type="file"
            accept=".ogg,.wav,.mp3,.webm,.m4a,audio/*"
            onChange={(e) => handleAddAttachmentFile('audio', e)}
            className="hidden"
            aria-label="Pilih lampiran audio"
          />

          <form
            onSubmit={(e) => void handleComposerSubmit(e)}
            className="rounded-2xl border border-beesa-border bg-white p-2.5 shadow-sm focus-within:border-beesa-amber"
          >
            {pendingAttachments.length > 0 && (
              <div className="mb-2 flex flex-wrap gap-1.5">
                {pendingAttachments.map((att) => (
                  <span
                    key={att.id}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-beesa-amber-soft/50 px-2 py-1 text-[11px] font-medium text-beesa-amber-hover"
                  >
                    <AttachmentKindIcon kind={att.kind} />
                    <span className="max-w-[150px] truncate">{att.file.name}</span>
                    <button
                      type="button"
                      onClick={() => handleRemoveAttachment(att.id)}
                      aria-label={`Hapus lampiran ${att.file.name}`}
                      className="opacity-70 hover:opacity-100"
                    >
                      <X className="h-3 w-3" strokeWidth={2} />
                    </button>
                  </span>
                ))}
              </div>
            )}

            {recording ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-rose-800">
                <span className="inline-flex items-center gap-2 font-mono text-xs font-semibold tabular-nums">
                  <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-rose-600" />
                  Merekam {formatDuration(recordingSeconds)}
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={handleStopAndSendRecording}
                    className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-rose-700"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    <span>Kirim Suara</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleCancelRecording}
                    className="rounded-lg border border-rose-200 bg-white px-2 py-1 text-xs font-medium text-rose-700 hover:bg-rose-100"
                  >
                    Batal
                  </button>
                </div>
              </div>
            ) : (
              <>
                <textarea
                  rows={1}
                  value={question}
                  disabled={asking}
                  onChange={(e) => setQuestion(e.target.value)}
                  onKeyDown={handleTextareaKeyDown}
                  placeholder="Tanyakan apapun..."
                  aria-label="Tanyakan apapun ke Bee Assistant"
                  className="w-full resize-none bg-transparent px-1.5 py-1 text-[13px] leading-snug text-beesa-ink placeholder:text-slate-400 focus:outline-none disabled:opacity-60"
                />

                <div className="mt-2 flex items-center justify-between">
                  <div className="relative" ref={attachMenuRef}>
                    <button
                      type="button"
                      disabled={asking}
                      onClick={() => setAttachMenuOpen((prev) => !prev)}
                      aria-expanded={attachMenuOpen}
                      aria-label="Tambah lampiran gambar, dokumen, atau audio"
                      title="Tambah Gambar, Dokumen, atau Audio"
                      className="flex h-8 w-8 items-center justify-center rounded-full border border-amber-200 bg-beesa-amber-soft/50 text-beesa-amber-hover transition hover:bg-beesa-amber-soft disabled:opacity-50"
                    >
                      <Plus className="h-4 w-4" strokeWidth={2} />
                    </button>

                    {attachMenuOpen && (
                      <div className="absolute bottom-10 left-0 z-30 w-48 rounded-xl border border-beesa-border bg-white p-1.5 shadow-lg">
                        <button
                          type="button"
                          onClick={() => imageInputRef.current?.click()}
                          className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-beesa-ink transition hover:bg-beesa-amber-soft/40"
                        >
                          <Image className="h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.8} />
                          <div>
                            <p className="text-xs font-semibold leading-none">Gambar</p>
                            <p className="mt-0.5 text-[10px] text-beesa-muted">PNG, JPG, WEBP</p>
                          </div>
                        </button>
                        <button
                          type="button"
                          onClick={() => docInputRef.current?.click()}
                          className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-beesa-ink transition hover:bg-beesa-amber-soft/40"
                        >
                          <FileText className="h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.8} />
                          <div>
                            <p className="text-xs font-semibold leading-none">Dokumen</p>
                            <p className="mt-0.5 text-[10px] text-beesa-muted">PDF, CSV, XLSX</p>
                          </div>
                        </button>
                        <button
                          type="button"
                          onClick={() => audioInputRef.current?.click()}
                          className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-beesa-ink transition hover:bg-beesa-amber-soft/40"
                        >
                          <Volume2 className="h-4 w-4 shrink-0 text-beesa-amber" strokeWidth={1.8} />
                          <div>
                            <p className="text-xs font-semibold leading-none">Audio</p>
                            <p className="mt-0.5 text-[10px] text-beesa-muted">MP3, OGG, WAV</p>
                          </div>
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Revision #5: Mic matches other action button styling */}
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={asking}
                      onClick={() => void handleStartRecording()}
                      aria-label="Rekam suara"
                      title="Rekam suara"
                      className="flex h-8 w-8 items-center justify-center rounded-full border border-amber-200 bg-beesa-amber-soft/50 text-beesa-amber-hover transition hover:bg-beesa-amber-soft disabled:opacity-50"
                    >
                      <Mic className="h-4 w-4" strokeWidth={1.8} />
                    </button>

                    <button
                      type="submit"
                      disabled={asking || !canSend}
                      aria-label="Kirim pertanyaan"
                      title="Kirim pertanyaan"
                      className={`flex h-8 w-8 items-center justify-center rounded-full transition ${
                        canSend && !asking
                          ? 'bg-beesa-amber text-white hover:bg-beesa-amber-hover'
                          : 'border border-amber-200 bg-beesa-amber-soft/50 text-beesa-amber-hover/60 disabled:cursor-not-allowed'
                      }`}
                    >
                      <ArrowUp className="h-4 w-4" strokeWidth={2.1} />
                    </button>
                  </div>
                </div>
              </>
            )}
          </form>
        </div>
      </div>

      {/* Slide-Over History Drawer Triggered by Top-Left Hamburger */}
      {historyDrawerOpen && (
        <div className="absolute inset-0 z-30 flex">
          <aside className="flex h-full w-[285px] max-w-[88%] flex-col border-r border-amber-200/80 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-amber-200/80 px-3.5 py-2.5">
              <span className="text-xs font-semibold text-beesa-ink">Riwayat Chat</span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  disabled={loadingSessions}
                  onClick={() => void refreshSessions()}
                  title="Muat ulang riwayat"
                  aria-label="Muat ulang riwayat"
                  className="inline-flex h-7 w-7 items-center justify-center rounded-full text-beesa-muted transition hover:bg-beesa-amber-soft/70 hover:text-beesa-amber-hover disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-4 w-4 ${loadingSessions ? 'animate-spin' : ''}`}
                    strokeWidth={1.8}
                  />
                </button>
                <button
                  type="button"
                  onClick={() => setHistoryDrawerOpen(false)}
                  title="Tutup Riwayat"
                  aria-label="Tutup Riwayat"
                  className="rounded-[2px] p-1 text-beesa-muted transition hover:bg-beesa-amber-soft/50 hover:text-beesa-amber-hover"
                >
                  <X className="h-4 w-4" strokeWidth={1.8} />
                </button>
              </div>
            </div>

            <div className="border-b border-amber-200/60 p-3">
              <button
                type="button"
                disabled={asking || recording}
                onClick={handleNewSession}
                className="flex w-full items-center justify-center gap-1.5 rounded-[2px] bg-beesa-amber px-3 py-2 text-xs font-semibold text-white transition hover:bg-beesa-amber-hover disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" strokeWidth={2} />
                <span>Chat Baru</span>
              </button>
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto py-2.5">
              <div>
                <div className="px-3 pb-1 text-[10.5px] font-bold uppercase tracking-[0.06em] text-beesa-amber-hover">
                  Disematkan ({pinnedSessions.length})
                </div>
                {pinnedSessions.length === 0 ? (
                  <p className="px-3 py-1.5 text-[11px] text-beesa-muted">
                    Belum ada riwayat disematkan.
                  </p>
                ) : (
                  <div className="divide-y divide-amber-100">
                    {pinnedSessions.map(renderHistoryRow)}
                  </div>
                )}
              </div>

              <div>
                <div className="px-3 pb-1 text-[10.5px] font-bold uppercase tracking-[0.06em] text-beesa-amber-hover">
                  Riwayat Terbaru ({recentSessions.length})
                </div>
                {loadingSessions && sessions.length === 0 ? (
                  <p className="px-3 py-3 text-center text-[11px] text-beesa-muted">
                    Memuat riwayat percakapan...
                  </p>
                ) : recentSessions.length === 0 ? (
                  <p className="px-3 py-1.5 text-[11px] text-beesa-muted">
                    Belum ada riwayat terbaru.
                  </p>
                ) : (
                  <div className="divide-y divide-amber-100">
                    {recentSessions.map(renderHistoryRow)}
                  </div>
                )}
              </div>
            </div>
          </aside>

          <div
            className="flex-1 bg-beesa-slate-deep/25"
            onClick={() => setHistoryDrawerOpen(false)}
          />
        </div>
      )}
    </div>
  );
};
