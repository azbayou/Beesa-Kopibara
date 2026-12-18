import test from 'node:test';
import assert from 'node:assert/strict';
import {
  classifyOrderCategory,
  countOrdersByCategory,
  filterOrdersByCategory,
  formatOrderChatDraft,
  ORDER_CATEGORY_TABS,
  validateCheckoutContact,
} from '../src/hooks/storefrontOrderHelpers.ts';

test('ORDER_CATEGORY_TABS defines all 5 tabs in exact order', () => {
  assert.deepEqual(
    ORDER_CATEGORY_TABS.map((t) => t.key),
    ['ALL', 'BELUM_BAYAR', 'DIKEMAS', 'DIKIRIM', 'SELESAI']
  );
  assert.deepEqual(
    ORDER_CATEGORY_TABS.map((t) => t.label),
    ['Semua', 'Belum Bayar', 'Dikemas', 'Dikirim', 'Selesai']
  );
});

test('classifyOrderCategory maps unpaid/pending payment to BELUM_BAYAR and PAID/PACKED/SHIPPED/DELIVERED correctly', () => {
  assert.equal(classifyOrderCategory({ payment_status: 'UNPAID', order_status: 'PAID' }), 'BELUM_BAYAR');
  assert.equal(classifyOrderCategory({ payment_status: 'PENDING', order_status: 'PENDING' }), 'BELUM_BAYAR');
  assert.equal(classifyOrderCategory({ payment_status: 'PAID', order_status: 'PAID' }), 'DIKEMAS');
  assert.equal(classifyOrderCategory({ payment_status: 'PAID', order_status: 'PACKED' }), 'DIKEMAS');
  assert.equal(classifyOrderCategory({ payment_status: 'PAID', order_status: 'SHIPPED' }), 'DIKIRIM');
  assert.equal(classifyOrderCategory({ payment_status: 'PAID', order_status: 'DELIVERED' }), 'SELESAI');
});

test('filterOrdersByCategory and countOrdersByCategory group orders accurately', () => {
  const sampleOrders = [
    { id: '1', payment_status: 'UNPAID', order_status: 'PAID' },
    { id: '2', payment_status: 'PAID', order_status: 'PAID' },
    { id: '3', payment_status: 'PAID', order_status: 'PACKED' },
    { id: '4', payment_status: 'PAID', order_status: 'SHIPPED' },
    { id: '5', payment_status: 'PAID', order_status: 'DELIVERED' },
  ];

  const counts = countOrdersByCategory(sampleOrders);
  assert.deepEqual(counts, {
    ALL: 5,
    BELUM_BAYAR: 1,
    DIKEMAS: 2,
    DIKIRIM: 1,
    SELESAI: 1,
  });

  assert.equal(filterOrdersByCategory(sampleOrders, 'ALL').length, 5);
  assert.deepEqual(
    filterOrdersByCategory(sampleOrders, 'BELUM_BAYAR').map((o) => o.id),
    ['1']
  );
  assert.deepEqual(
    filterOrdersByCategory(sampleOrders, 'DIKEMAS').map((o) => o.id),
    ['2', '3']
  );
  assert.deepEqual(
    filterOrdersByCategory(sampleOrders, 'DIKIRIM').map((o) => o.id),
    ['4']
  );
  assert.deepEqual(
    filterOrdersByCategory(sampleOrders, 'SELESAI').map((o) => o.id),
    ['5']
  );
});

test('formatOrderChatDraft includes order ID, branch, items, total, status, and optional tracking number', () => {
  const withShipment = formatOrderChatDraft({
    id: 'ORD-20261217-01',
    kota: 'Surabaya',
    order_status: 'SHIPPED',
    payment_status: 'PAID',
    total_amount: 170000,
    items: [{ name: 'Kopi Arabika 250g', qty: 2 }],
    shipment: { courier_name: 'JNE Regular', tracking_number: 'KBR-123' },
  });

  assert.ok(withShipment.startsWith('Halo Barista Kopibara Surabaya, '));
  assert.ok(withShipment.includes('#ORD-20261217-01'));
  assert.ok(withShipment.includes('2× Kopi Arabika 250g'));
  assert.ok(withShipment.includes('Rp 170.000'));
  assert.ok(withShipment.includes('Status: Dikirim'));
  assert.ok(withShipment.includes('Resi JNE Regular KBR-123'));

  const withoutShipment = formatOrderChatDraft({
    id: 'ORD-20261217-02',
    kota: 'Jakarta',
    order_status: 'PAID',
    payment_status: 'PAID',
    total_amount: 85000,
    items: [{ name: 'Kopi Arabika 250g', qty: 1 }],
    shipment: null,
  });

  assert.ok(withoutShipment.startsWith('Halo Barista Kopibara Jakarta, '));
  assert.ok(withoutShipment.includes('#ORD-20261217-02'));
  assert.ok(withoutShipment.includes('Status: Lunas'));
  assert.equal(withoutShipment.includes('Resi'), false);
});

test('validateCheckoutContact blocks missing name, missing phone, or both with required Indonesian notification', () => {
  const emptyBoth = validateCheckoutContact('', '');
  assert.equal(emptyBoth.ok, false);
  assert.equal(emptyBoth.missingName, true);
  assert.equal(emptyBoth.missingPhone, true);
  assert.ok(emptyBoth.error.includes('Nama dan nomor WhatsApp wajib diisi'));

  const missingPhone = validateCheckoutContact('Budi', '   ');
  assert.equal(missingPhone.ok, false);
  assert.equal(missingPhone.missingName, false);
  assert.equal(missingPhone.missingPhone, true);
  assert.ok(missingPhone.error.includes('Nama dan nomor WhatsApp wajib diisi'));

  const missingName = validateCheckoutContact('   ', '081234567890');
  assert.equal(missingName.ok, false);
  assert.equal(missingName.missingName, true);
  assert.equal(missingName.missingPhone, false);
  assert.ok(missingName.error.includes('Nama dan nomor WhatsApp wajib diisi'));

  const shortName = validateCheckoutContact('A', '081234567890');
  assert.equal(shortName.ok, false);
  assert.equal(shortName.missingName, true);
  assert.equal(shortName.missingPhone, false);
  assert.ok(shortName.error.includes('minimal 2 karakter'));

  const valid = validateCheckoutContact('  Budi Santoso ', ' 081234567890 ');
  assert.equal(valid.ok, true);
  assert.equal(valid.missingName, false);
  assert.equal(valid.missingPhone, false);
  assert.equal(valid.trimmedName, 'Budi Santoso');
  assert.equal(valid.trimmedPhone, '081234567890');
  assert.equal(valid.error, '');
});
