import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildThinkingSteps,
  parseInlineTokens,
  parseMarkdownBlocks,
} from '../src/utils/assistantFormat.ts';

test('parseMarkdownBlocks formats Regional Analyst SOP reply cleanly without raw markdown or leaking source into paragraph', () => {
  const sample = [
    'Kalau menjalankan peran Analis Regional, aturan utamanya:',
    '- **Cakupan tugas:** pantau performa cabang target, evaluasi stok dan produk terlaris.',
    '- **Sumber angka:** gunakan hanya layer Gold (`mart.*`) dan transaksi berstatus `APPROVED` yang lolos DQ Gate. Jangan gunakan `PENDING`, `REJECTED`, data `raw.*`, atau `stg.*` untuk klaim performa.',
    '- **Perbandingan dan pelaporan:** Perubahan -5% hingga +5% dilaporkan stabil; *gunakan rata-rata harian*.',
    '',
    'Sumber: 04-panduan-analisis-regional-dan-standar-pelaporan.md',
  ].join('\n');

  const parsed = parseMarkdownBlocks(sample);
  assert.deepEqual(parsed.sources, [
    '04-panduan-analisis-regional-dan-standar-pelaporan.md',
  ]);
  assert.equal(parsed.blocks.length, 2);
  assert.deepEqual(parsed.blocks[0], {
    type: 'paragraph',
    text: 'Kalau menjalankan peran Analis Regional, aturan utamanya:',
  });
  assert.equal(parsed.blocks[1].type, 'ul');
  assert.equal(parsed.blocks[1].items.length, 3);

  const secondBulletTokens = parseInlineTokens(parsed.blocks[1].items[1]);
  assert.deepEqual(
    secondBulletTokens.filter((t) => t.type === 'code').map((t) => t.text),
    ['mart.*', 'APPROVED', 'PENDING', 'REJECTED', 'raw.*', 'stg.*']
  );
  assert.equal(secondBulletTokens[0].type, 'bold');
  assert.equal(secondBulletTokens[0].text, 'Sumber angka:');

  const thirdBulletTokens = parseInlineTokens(parsed.blocks[1].items[2]);
  assert.ok(
    thirdBulletTokens.some(
      (t) => t.type === 'italic' && t.text === 'gunakan rata-rata harian'
    )
  );
  assert.ok(
    thirdBulletTokens.some(
      (t) => t.type === 'text' && t.text.includes('-5% hingga +5%')
    )
  );
});

test('parseMarkdownBlocks handles headings, ordered lists, horizontal rules, and multiple Sumber lines', () => {
  const sample = [
    '### Ringkasan Cabang',
    '1. **Jakarta** — Hub utama Jabodetabek (`-V60`).',
    '2. **Bandung** — Hub Jawa Barat.',
    '---',
    'Total 3 *produk* unggulan tersedia.',
    'Sumber: 01-profil-kopibara-dan-aturan-umum-karyawan.md',
    '- Sumber: 02-sop-operasional-cabang-pesanan-stok-dan-chat.md',
  ].join('\n');

  const parsed = parseMarkdownBlocks(sample);
  assert.equal(parsed.blocks[0].type, 'heading');
  assert.equal(parsed.blocks[1].type, 'ol');
  assert.equal(parsed.blocks[1].items.length, 2);
  assert.deepEqual(parsed.blocks[2], { type: 'hr' });
  assert.equal(parsed.blocks[3].type, 'paragraph');
  assert.deepEqual(parsed.sources, [
    '01-profil-kopibara-dan-aturan-umum-karyawan.md',
    '02-sop-operasional-cabang-pesanan-stok-dan-chat.md',
  ]);
});

test('buildThinkingSteps picks contextual steps for SOP, analytics DB, mixed, and voice modes', () => {
  const sopSteps = buildThinkingSteps(
    'sebagai Analis Regional, apa aturan yang perlu gue tau?',
    'text'
  );
  assert.deepEqual(sopSteps, [
    'Memeriksa maksud pertanyaan',
    'Memilih mode pencarian',
    'Mencari dokumen yang relevan',
    'Menyusun jawaban',
  ]);

  const dbSteps = buildThinkingSteps(
    'Bandingkan omzet semua cabang minggu ini vs minggu lalu',
    'text'
  );
  assert.deepEqual(dbSteps, [
    'Memeriksa maksud pertanyaan',
    'Memilih mode pencarian',
    'Mencari data dari database',
    'Menyusun jawaban',
  ]);

  const mixedSteps = buildThinkingSteps(
    'Bagaimana aturan stok menipis dan cabang mana yang omzetnya turun?',
    'text'
  );
  assert.equal(mixedSteps[2], 'Mencari data & dokumen terkait');

  const voiceSteps = buildThinkingSteps('Pertanyaan Suara', 'voice');
  assert.equal(voiceSteps[0], 'Mentranskripsi rekaman suara');
  assert.equal(voiceSteps[3], 'Menyusun jawaban & audio');
});
