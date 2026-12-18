export type InlineToken =
  | { type: 'text'; text: string }
  | { type: 'bold'; text: string }
  | { type: 'italic'; text: string }
  | { type: 'code'; text: string };

export type MarkdownBlock =
  | { type: 'heading'; level: number; text: string }
  | { type: 'paragraph'; text: string }
  | { type: 'ul'; items: string[] }
  | { type: 'ol'; items: string[] }
  | { type: 'hr' };

export function extractSourcesAndBody(raw: string): {
  body: string;
  sources: string[];
} {
  const normalized = (raw || '').replace(/\r\n/g, '\n');
  const lines = normalized.split('\n');
  const bodyLines: string[] = [];
  const sources: string[] = [];
  const seen = new Set<string>();

  for (const line of lines) {
    const trimmed = line.trim();
    const match = trimmed.match(
      /^(?:[-*•]\s*)?\*{0,2}Sumber\s*:\*{0,2}\s*(.+)$/i
    );
    if (match) {
      const cleaned = match[1]
        .replace(/[`*_]+/g, '')
        .trim()
        .replace(/[.,;]+$/, (dot) => (dot === ',' || dot === ';' ? '' : dot));
      if (cleaned && !seen.has(cleaned.toLowerCase())) {
        seen.add(cleaned.toLowerCase());
        sources.push(cleaned);
      }
      continue;
    }
    bodyLines.push(line);
  }

  while (bodyLines.length > 0 && bodyLines[0].trim() === '') {
    bodyLines.shift();
  }
  while (bodyLines.length > 0 && bodyLines[bodyLines.length - 1].trim() === '') {
    bodyLines.pop();
  }

  return {
    body: bodyLines.join('\n'),
    sources,
  };
}

function parseEmphasisTokens(segment: string): InlineToken[] {
  if (!segment) return [];
  const tokens: InlineToken[] = [];
  const pattern = /\*\*([^\n]+?)\*\*|(?<!\*)\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(segment)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({
        type: 'text',
        text: segment.slice(lastIndex, match.index),
      });
    }
    if (match[1] !== undefined) {
      tokens.push({ type: 'bold', text: match[1] });
    } else if (match[2] !== undefined) {
      tokens.push({ type: 'italic', text: match[2] });
    }
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < segment.length) {
    tokens.push({
      type: 'text',
      text: segment.slice(lastIndex),
    });
  }

  return tokens;
}

export function parseInlineTokens(text: string): InlineToken[] {
  if (!text) return [];
  const tokens: InlineToken[] = [];
  const codePattern = /`([^`\n]+)`/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = codePattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push(...parseEmphasisTokens(text.slice(lastIndex, match.index)));
    }
    tokens.push({ type: 'code', text: match[1] });
    lastIndex = codePattern.lastIndex;
  }

  if (lastIndex < text.length) {
    tokens.push(...parseEmphasisTokens(text.slice(lastIndex)));
  }

  return tokens;
}

export function parseMarkdownBlocks(raw: string): {
  blocks: MarkdownBlock[];
  sources: string[];
} {
  const { body, sources } = extractSourcesAndBody(raw);
  if (!body) {
    return { blocks: [], sources };
  }

  const lines = body.split('\n');
  const blocks: MarkdownBlock[] = [];
  let paragraphLines: string[] = [];
  let currentList: { type: 'ul' | 'ol'; items: string[] } | null = null;

  const flushParagraph = () => {
    if (paragraphLines.length > 0) {
      blocks.push({
        type: 'paragraph',
        text: paragraphLines.join(' ').replace(/\s{2,}/g, ' ').trim(),
      });
      paragraphLines = [];
    }
  };

  const flushList = () => {
    if (currentList && currentList.items.length > 0) {
      blocks.push({ type: currentList.type, items: currentList.items });
    }
    currentList = null;
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();

    if (!trimmed) {
      flushParagraph();
      flushList();
      continue;
    }

    if (/^[-*_]{3,}$/.test(trimmed)) {
      flushParagraph();
      flushList();
      blocks.push({ type: 'hr' });
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      flushParagraph();
      flushList();
      blocks.push({
        type: 'heading',
        level: headingMatch[1].length,
        text: headingMatch[2].trim(),
      });
      continue;
    }

    const ulMatch = rawLine.match(/^\s*[-*•]\s+(.+)$/);
    if (ulMatch) {
      flushParagraph();
      if (!currentList || currentList.type !== 'ul') {
        flushList();
        currentList = { type: 'ul', items: [] };
      }
      currentList.items.push(ulMatch[1].trim());
      continue;
    }

    const olMatch = rawLine.match(/^\s*\d+[.)]\s+(.+)$/);
    if (olMatch) {
      flushParagraph();
      if (!currentList || currentList.type !== 'ol') {
        flushList();
        currentList = { type: 'ol', items: [] };
      }
      currentList.items.push(olMatch[1].trim());
      continue;
    }

    if (currentList && /^\s{2,}\S/.test(rawLine) && currentList.items.length > 0) {
      const idx = currentList.items.length - 1;
      currentList.items[idx] = `${currentList.items[idx]} ${trimmed}`;
      continue;
    }

    flushList();
    paragraphLines.push(trimmed);
  }

  flushParagraph();
  flushList();

  return { blocks, sources };
}

export function buildThinkingSteps(
  prompt: string,
  mode: 'text' | 'voice'
): string[] {
  if (mode === 'voice') {
    return [
      'Mentranskripsi rekaman suara',
      'Memeriksa maksud pertanyaan',
      'Mencari data & dokumen terkait',
      'Menyusun jawaban & audio',
    ];
  }

  const lower = (prompt || '').toLowerCase();
  const isSop =
    /\b(sop|aturan|kebijakan|rbac|peran|role|akses|syarat|panduan|ketentuan|folder|dokumen|eskalasi|cabang resmi|hub|sku|profil|prosedur|izin|wewenang|dq gate|analis)\b/i.test(
      lower
    );
  const isData =
    /\b(omzet|penjualan|trx|transaksi|unit|aov|rata-rata|tren|grafik|bandingkan|perbandingan|terlaris|top|stok|freshness|kanal|toko|marketplace|web|jakarta|bandung|surabaya|medan|makassar|minggu|bulan|hari|tanggal|kemarin|nov|des|okt|sep|berapa)\b/i.test(
      lower
    );

  if (isSop && !isData) {
    return [
      'Memeriksa maksud pertanyaan',
      'Memilih mode pencarian',
      'Mencari dokumen yang relevan',
      'Menyusun jawaban',
    ];
  }

  if (isData && !isSop) {
    return [
      'Memeriksa maksud pertanyaan',
      'Memilih mode pencarian',
      'Mencari data dari database',
      'Menyusun jawaban',
    ];
  }

  return [
    'Memeriksa maksud pertanyaan',
    'Memilih mode pencarian',
    'Mencari data & dokumen terkait',
    'Menyusun jawaban',
  ];
}
