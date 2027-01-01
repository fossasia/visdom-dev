/* Copyright 2017-present, The Visdom Authors */
import { describe, expect, it } from 'vitest';

import { cachedGet, clearRequestCache, invalidate } from '../requestCache';

describe('cachedGet', () => {
  it('does not keep an answer that arrives after the cache was cleared', async () => {
    let finish;
    const first = cachedGet('/usage', () => new Promise((resolve) => { finish = resolve; }));
    clearRequestCache();
    finish({ owner: 'previous' });
    await first;

    const fresh = await cachedGet('/usage', () => Promise.resolve({ owner: 'current' }));

    expect(fresh).toEqual({ owner: 'current' });
  });

  it('does not cache an in-flight response that resolves after invalidate', async () => {
    clearRequestCache();
    let finish;
    const stale = cachedGet('/keys', () => new Promise((resolve) => { finish = resolve; }));

    invalidate('/keys');
    finish([{ id: 'revoked-key' }]);
    await stale;

    const fresh = await cachedGet('/keys', () => Promise.resolve([]));

    expect(fresh).toEqual([]);
  });

  it('does not let a slower request overwrite a newer force: true response', async () => {
    clearRequestCache();
    let finishOld;
    let finishNew;
    const older = cachedGet('/keys', () => new Promise((resolve) => { finishOld = resolve; }));
    const newer = cachedGet(
      '/keys',
      () => new Promise((resolve) => { finishNew = resolve; }),
      { force: true }
    );

    finishNew([]);
    await newer;
    finishOld([{ id: 'stale-key' }]);
    await older;

    const cached = await cachedGet('/keys', () => Promise.resolve([{ id: 'unexpected-refetch' }]));

    expect(cached).toEqual([]);
  });
});
