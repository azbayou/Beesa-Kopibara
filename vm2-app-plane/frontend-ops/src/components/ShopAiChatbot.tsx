import React, { useRef, useState } from 'react';
import { Plus, Send, X } from 'lucide-react';
import { useDismissableOverlay } from '../hooks/useDismissableOverlay';
import {
  askAiAssistant,
  formatRupiah,
  productFallbackSvg,
  ShopProduct,
} from '../services/shopApi';

interface ShopAiChatbotProps {
  buyerSessionId: string;
  activeBranch: string;
  onAddToCart: (product: ShopProduct) => void;
}

interface BotTurn {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  products?: ShopProduct[];
}

const QUICK_PROMPTS = [
  'Resep V60 untuk rasa manis dan bersih',
  'Beda karakter Arabika dan Robusta?',
  'Stok kopi Arabika di Surabaya',
  'Rekomendasi alat seduh di bawah 250rb',
];

export const ShopAiChatbot: React.FC<ShopAiChatbotProps> = ({
  buyerSessionId,
  activeBranch,
  onAddToCart,
}) => {
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(false);
  const popupRef = useRef<HTMLDivElement | null>(null);

  useDismissableOverlay({
    open,
    onClose: () => setOpen(false),
    priority: 30,
    containerRef: popupRef,
    closeOnOutsideClick: true,
  });
  const [turns, setTurns] = useState<BotTurn[]>([
    {
      id: 'welcome',
      role: 'assistant',
      text: 'Senja selalu punya cara memanggil pulang—lewat aroma kopi yang pelan-pelan diseduh. Saya Kafi. Mau ngobrol soal resep seduh, memilih biji yang pas dengan suasana hati, atau cek stok di cabang terdekat?',
    },
  ]);

  const sendQuery = async (text: string) => {
    const clean = text.trim();
    if (!clean || loading) return;
    setTurns((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: 'user', text: clean },
    ]);
    setQuestion('');
    setLoading(true);
    try {
      const res = await askAiAssistant(buyerSessionId, clean, activeBranch);
      setTurns((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          text: res.answer,
          products: res.products,
        },
      ]);
    } catch (err) {
      setTurns((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: 'assistant',
          text:
            err instanceof Error
              ? err.message
              : 'Maaf, Kafi sedang sibuk. Coba sesaat lagi.',
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="fixed bottom-5 right-6 z-30 inline-flex items-center gap-2 rounded-full border border-bara-turq bg-bara-pine py-1.5 pl-2 pr-4 text-[13px] font-semibold leading-none text-bara-linen shadow-lg transition hover:bg-bara-pine-deep"
      >
        <img
          src="/kopibara/barista-ai.webp"
          alt="Tanya Kafi"
          className="block h-[34px] w-auto shrink-0 object-contain"
        />
        <span>Tanya Kafi</span>
      </button>
    );
  }

  return (
    <div
      ref={popupRef}
      className="fixed bottom-5 right-6 z-30 flex h-[420px] max-h-[calc(100vh-96px)] w-[320px] max-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-2xl border border-bara-pine bg-bara-linen shadow-2xl"
    >
      <div className="flex items-center justify-between border-b border-bara-mist/20 bg-bara-pine px-4 py-2.5 text-bara-linen">
        <div className="flex items-center gap-2">
          <img
            src="/kopibara/barista-ai.webp"
            alt="Tanya Kafi"
            className="block h-8 w-auto shrink-0 object-contain"
          />
          <div>
            <div className="text-xs font-bold leading-tight">Tanya Kafi</div>
            <div className="text-[10.5px] text-bara-turq">
              Asisten Kopibara · resep &amp; stok
            </div>
          </div>
        </div>
        <button
          type="button"
          aria-label="Tutup asisten"
          onClick={() => setOpen(false)}
          className="rounded-full p-1 text-bara-mist transition hover:bg-white/10 hover:text-bara-linen"
        >
          <X className="h-4 w-4" strokeWidth={1.8} />
        </button>
      </div>

      {/* Quick Prompts */}
      <div className="flex gap-1.5 overflow-x-auto border-b border-bara-rule bg-bara-oat-mid px-3 py-2">
        {QUICK_PROMPTS.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => void sendQuery(q)}
            className="shrink-0 rounded-full border border-bara-rule bg-bara-linen px-2.5 py-1 text-[10.5px] font-medium text-bara-pine transition hover:border-bara-caramel hover:text-bara-caramel"
          >
            {q}
          </button>
        ))}
      </div>

      {/* Messages */}
      <div className="flex-1 space-y-2.5 overflow-y-auto bg-bara-oat p-3 text-xs">
        {turns.map((t) => (
          <div key={t.id} className="space-y-2">
            <div className={`flex ${t.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div
                className={`max-w-[88%] whitespace-pre-wrap rounded-2xl border px-3 py-2 leading-relaxed ${
                  t.role === 'user'
                    ? 'border-bara-pine bg-bara-pine text-bara-linen'
                    : 'border-bara-rule bg-bara-linen text-bara-ink'
                }`}
              >
                {t.text}
              </div>
            </div>

            {t.products && t.products.length > 0 && (
              <div className="space-y-1.5 pl-1">
                {t.products.map((p) => {
                  const isDifferentBranch = p.kota.toLowerCase() !== activeBranch.toLowerCase();
                  return (
                    <div
                      key={p.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-bara-rule bg-bara-linen p-2"
                    >
                      <div className="flex min-w-0 flex-1 items-center gap-2">
                        <img
                          src={p.image_url || productFallbackSvg(p.name, p.category)}
                          alt={p.name}
                          onError={(e) => {
                            e.currentTarget.src = productFallbackSvg(p.name, p.category);
                          }}
                          className="h-9 w-9 shrink-0 rounded-lg border border-bara-rule object-cover"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[11.5px] font-bold text-bara-pine">
                            {p.name}
                          </div>
                          <div className="text-[11px] text-bara-muted">
                            <span className="font-semibold text-bara-caramel tabular-nums">
                              {formatRupiah(p.price)}
                            </span>{' '}
                            · {p.kota}
                            {isDifferentBranch && (
                              <span className="ml-1 rounded-full bg-bara-oat-mid px-1.5 py-0.5 text-[9.5px] font-semibold text-bara-pine">
                                Cabang Lain
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={p.stock <= 0}
                        onClick={() => onAddToCart(p)}
                        className="inline-flex shrink-0 items-center gap-1 rounded-full bg-bara-caramel px-2.5 py-1 text-[11px] font-semibold text-bara-linen hover:bg-bara-caramel-hover disabled:opacity-40"
                      >
                        <Plus className="h-3 w-3" strokeWidth={1.7} />
                        <span>{p.stock > 0 ? 'Beli' : 'Habis'}</span>
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ))}
        {loading && (
          <div className="text-xs text-bara-muted">Kafi sedang menyeduh jawaban...</div>
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void sendQuery(question);
        }}
        className="flex items-center gap-2 border-t border-bara-rule bg-bara-linen p-2.5"
      >
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Tanya resep kopi atau stok..."
          className="flex-1 rounded-full border border-bara-rule bg-bara-oat px-3.5 py-1.5 text-xs text-bara-ink focus:border-bara-pine focus:outline-none"
        />
        <button
          type="submit"
          disabled={loading || !question.trim()}
          aria-label="Kirim pertanyaan"
          className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-bara-caramel text-bara-linen transition hover:bg-bara-caramel-hover disabled:opacity-50"
        >
          <Send className="h-3.5 w-3.5" strokeWidth={1.6} />
        </button>
      </form>
    </div>
  );
};
