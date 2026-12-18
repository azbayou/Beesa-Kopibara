import test from 'node:test';
import assert from 'node:assert/strict';
import { createLatestRequestTracker } from '../src/hooks/latestRequest.ts';

test('marks earlier request stale once a newer request starts', () => {
  const tracker = createLatestRequestTracker();
  const firstToken = tracker.next();
  const secondToken = tracker.next();

  assert.equal(tracker.isCurrent(firstToken), false);
  assert.equal(tracker.isCurrent(secondToken), true);
});

test('ignores out-of-order earlier response resolving after a newer request', async () => {
  const tracker = createLatestRequestTracker();
  let appliedProducts = ['initial'];

  const startFetch = (items) => {
    const token = tracker.next();
    let resolveFn;
    const promise = new Promise((resolve) => {
      resolveFn = resolve;
    }).then(() => {
      if (tracker.isCurrent(token)) {
        appliedProducts = items;
      }
      return tracker.isCurrent(token);
    });
    return { token, promise, resolve: resolveFn };
  };

  const searchReq = startFetch(['arabika-only']);
  const clearReq = startFetch(['all-12-products']);

  clearReq.resolve();
  const clearApplied = await clearReq.promise;
  assert.equal(clearApplied, true);
  assert.deepEqual(appliedProducts, ['all-12-products']);

  searchReq.resolve();
  const searchApplied = await searchReq.promise;
  assert.equal(searchApplied, false);
  assert.deepEqual(appliedProducts, ['all-12-products']);
});

test('invalidate marks active in-flight request stale', () => {
  const tracker = createLatestRequestTracker();
  const token = tracker.next();
  assert.equal(tracker.isCurrent(token), true);

  tracker.invalidate();
  assert.equal(tracker.isCurrent(token), false);
});
