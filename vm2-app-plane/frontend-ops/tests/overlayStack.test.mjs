import test from 'node:test';
import assert from 'node:assert/strict';
import { createOverlayStack } from '../src/hooks/overlayStack.ts';

test('dismisses highest-priority overlay first (Pindah Cabang 50 before Tanya Kafi 30)', () => {
  const stack = createOverlayStack();
  const lowId = Symbol('tanya-kafi');
  const highId = Symbol('pindah-cabang');
  let lowClosed = 0;
  let highClosed = 0;

  stack.register({
    id: lowId,
    priority: 30,
    onClose: () => {
      lowClosed += 1;
    },
    isDismissable: () => true,
  });

  stack.register({
    id: highId,
    priority: 50,
    onClose: () => {
      highClosed += 1;
    },
    isDismissable: () => true,
  });

  assert.equal(stack.isTopmost(lowId), false);
  assert.equal(stack.isTopmost(highId), true);
  assert.equal(stack.dismissTopmost(), true);
  assert.equal(highClosed, 1);
  assert.equal(lowClosed, 0);
});

test('breaks equal-priority ties by most recently registered (LIFO)', () => {
  const stack = createOverlayStack();
  const firstId = Symbol('first');
  const secondId = Symbol('second');
  let firstClosed = 0;
  let secondClosed = 0;

  stack.register({
    id: firstId,
    priority: 40,
    onClose: () => {
      firstClosed += 1;
    },
    isDismissable: () => true,
  });

  stack.register({
    id: secondId,
    priority: 40,
    onClose: () => {
      secondClosed += 1;
    },
    isDismissable: () => true,
  });

  assert.equal(stack.isTopmost(secondId), true);
  assert.equal(stack.dismissTopmost(), true);
  assert.equal(secondClosed, 1);
  assert.equal(firstClosed, 0);
});

test('does not fall through when topmost overlay is locked (checkingOut === true)', () => {
  const stack = createOverlayStack();
  const lowId = Symbol('tanya-kafi');
  const lockedId = Symbol('cart-drawer');
  let lowClosed = 0;
  let lockedClosed = 0;

  stack.register({
    id: lowId,
    priority: 30,
    onClose: () => {
      lowClosed += 1;
    },
    isDismissable: () => true,
  });

  stack.register({
    id: lockedId,
    priority: 40,
    onClose: () => {
      lockedClosed += 1;
    },
    isDismissable: () => false,
  });

  assert.equal(stack.dismissTopmost(), false);
  assert.equal(lockedClosed, 0);
  assert.equal(lowClosed, 0);
});

test('unregister is idempotent and restores lower overlay as topmost', () => {
  const stack = createOverlayStack();
  const lowId = Symbol('tanya-kafi');
  const highId = Symbol('pindah-cabang');

  stack.register({
    id: lowId,
    priority: 30,
    onClose: () => {},
    isDismissable: () => true,
  });

  const unregisterHigh = stack.register({
    id: highId,
    priority: 50,
    onClose: () => {},
    isDismissable: () => true,
  });

  unregisterHigh();
  unregisterHigh();

  assert.equal(stack.size(), 1);
  assert.equal(stack.isTopmost(lowId), true);
});

test('dismissTopmost returns false when stack is empty', () => {
  const stack = createOverlayStack();
  assert.equal(stack.getTopmost(), null);
  assert.equal(stack.dismissTopmost(), false);
});
