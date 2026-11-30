/* Copyright 2017-present, The Visdom Authors */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { dismissToast, showToast, subscribeToasts } from '../toastBus';

describe('toastBus', () => {
  let listener;
  let unsubscribe;

  beforeEach(() => {
    listener = vi.fn();
    unsubscribe = subscribeToasts(listener);
  });

  afterEach(() => {
    unsubscribe();
    vi.restoreAllMocks();
  });

  it('emits an add action with the default options', () => {
    const id = showToast('Saved');

    expect(listener).toHaveBeenCalledWith({
      type: 'add',
      toast: {
        id,
        message: 'Saved',
        type: 'info',
        duration: 4000,
        position: 'top-right',
        shape: 'rect',
      },
    });
  });

  it('passes the type and options through', () => {
    const id = showToast('Copied', 'success', {
      duration: 1500,
      position: 'bottom-center',
      shape: 'pill',
    });

    expect(listener).toHaveBeenCalledWith({
      type: 'add',
      toast: {
        id,
        message: 'Copied',
        type: 'success',
        duration: 1500,
        position: 'bottom-center',
        shape: 'pill',
      },
    });
  });

  it('gives every toast a different id, even within the same millisecond', () => {
    vi.spyOn(Date, 'now').mockReturnValue(1000);

    const first = showToast('One');
    const second = showToast('Two');

    expect(first).not.toBe(second);
  });

  it('emits a dismiss action with the id', () => {
    dismissToast('toast-123');

    expect(listener).toHaveBeenCalledWith({ type: 'dismiss', id: 'toast-123' });
  });

  it('sends every action to all subscribers', () => {
    const other = vi.fn();
    const unsubscribeOther = subscribeToasts(other);

    showToast('Saved');

    expect(listener).toHaveBeenCalledTimes(1);
    expect(other).toHaveBeenCalledTimes(1);
    unsubscribeOther();
  });

  it('stops sending actions after unsubscribing', () => {
    unsubscribe();

    showToast('Saved');
    dismissToast('toast-123');

    expect(listener).not.toHaveBeenCalled();
  });
});
