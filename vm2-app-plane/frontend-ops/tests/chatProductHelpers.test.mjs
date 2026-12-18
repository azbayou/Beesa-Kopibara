import test from 'node:test';
import assert from 'node:assert/strict';
import {
  resolveAttachmentBranchCity,
  validateRecommendedProductForCart,
} from '../src/hooks/chatProductHelpers.ts';

test('resolveAttachmentBranchCity resolves kota from matching seller_id first', () => {
  const sellers = [{ id: 'kopibara-surabaya', kota: 'Surabaya' }];
  const att = { seller_id: 'kopibara-surabaya', seller_name: 'Kopibara Jakarta' };
  assert.equal(resolveAttachmentBranchCity(att, sellers, 'Jakarta'), 'Surabaya');
});

test('resolveAttachmentBranchCity falls back to seller_name city match and then fallbackBranch', () => {
  const sellers = [];
  assert.equal(
    resolveAttachmentBranchCity({ seller_name: 'Kopibara Bandung' }, sellers, 'Jakarta'),
    'Bandung'
  );
  assert.equal(
    resolveAttachmentBranchCity({ seller_name: 'Kopibara Roastery' }, sellers, 'Jakarta'),
    'Jakarta'
  );
});

test('validateRecommendedProductForCart rejects missing, inactive, and zero-stock products', () => {
  assert.deepEqual(validateRecommendedProductForCart(null), {
    ok: false,
    error: 'Produk tidak tersedia di etalase saat ini.',
  });

  assert.deepEqual(validateRecommendedProductForCart({ is_active: false, stock: 10 }), {
    ok: false,
    error: 'Produk ini sedang tidak aktif di etalase.',
  });

  assert.deepEqual(validateRecommendedProductForCart({ is_active: true, stock: 0 }), {
    ok: false,
    error: 'Maaf, stok produk ini sedang habis.',
  });

  assert.deepEqual(validateRecommendedProductForCart({ is_active: true, stock: 5 }), {
    ok: true,
    error: '',
  });
});
