/* Copyright 2017-present, The Visdom Authors */

import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  showToast: vi.fn(() => 'toast-id'),
  dismissToast: vi.fn(),
}));

vi.mock('../toastBus', () => ({
  showToast: mocks.showToast,
  dismissToast: mocks.dismissToast,
}));

import { useToast } from '../useToast';

describe('useToast', () => {
  beforeEach(() => {
    mocks.showToast.mockClear();
    mocks.dismissToast.mockClear();
  });

  it('returns the same toast object on every call', () => {
    expect(useToast()).toBe(useToast());
  });

  it.each(['success', 'error', 'info', 'warning'])(
    '%s() shows a toast of that type and returns its id',
    (type) => {
      const options = { duration: 1000 };

      const id = useToast()[type]('Hello', options);

      expect(mocks.showToast).toHaveBeenCalledWith('Hello', type, options);
      expect(id).toBe('toast-id');
    }
  );

  it('show() passes its arguments straight to showToast and returns the id', () => {
    const id = useToast().show('Hello', 'warning', { shape: 'pill' });

    expect(mocks.showToast).toHaveBeenCalledWith('Hello', 'warning', { shape: 'pill' });
    expect(id).toBe('toast-id');
  });

  it('dismiss() dismisses the toast with that id', () => {
    useToast().dismiss('toast-id');

    expect(mocks.dismissToast).toHaveBeenCalledWith('toast-id');
  });
});
