/* Copyright 2017-present, The Visdom Authors */

import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  EXPIRY_PRESETS,
  ROLE_BADGE,
  describeExpiry,
  parseApiError,
  redirectAfterAuth,
  resolveExpiresAt,
  resolvePostAuthTarget,
} from '../helpers';

describe('ROLE_BADGE and EXPIRY_PRESETS', () => {
  it('maps workspace roles to CSS badge classes', () => {
    expect(ROLE_BADGE).toEqual({
      admin: 'gc-badge-admin',
      member: 'gc-badge-member',
      viewer: 'gc-badge-viewer',
    });
  });

  it('defines expected expiration preset values', () => {
    expect(EXPIRY_PRESETS.map((p) => p.value)).toEqual(['none', '7', '30', '60', '90', 'custom']);
  });
});

describe('parseApiError', () => {
  it('returns string detail from response', () => {
    const err = { response: { data: { detail: 'Workspace slug already exists.' } } };
    expect(parseApiError(err, 'Fallback')).toBe('Workspace slug already exists.');
  });

  it('joins validation messages when detail is an array', () => {
    const err = {
      response: {
        data: {
          detail: [{ msg: 'Field required' }, { msg: 'Invalid format' }],
        },
      },
    };
    expect(parseApiError(err, 'Fallback')).toBe('Field required, Invalid format');
  });

  it('falls back when detail string is empty or whitespace-only', () => {
    expect(parseApiError({ response: { data: { detail: '' } } }, 'Fallback')).toBe('Fallback');
    expect(parseApiError({ response: { data: { detail: '   ' } } }, 'Fallback')).toBe('Fallback');
  });

  it('falls back when detail array is empty, whitespace-only, or lacks valid msg fields', () => {
    expect(parseApiError({ response: { data: { detail: [] } } }, 'Fallback')).toBe('Fallback');
    expect(parseApiError({ response: { data: { detail: [{ msg: '   ' }, { msg: '\t\n' }] } } }, 'Fallback')).toBe('Fallback');
    expect(parseApiError({ response: { data: { detail: [null, {}] } } }, 'Fallback')).toBe('Fallback');
  });

  it('handles null, undefined, and network errors without throwing', () => {
    expect(parseApiError(null)).toBe('An error occurred.');
    expect(parseApiError(undefined, 'Custom fallback')).toBe('Custom fallback');
    expect(parseApiError(new Error('Network Error'), 'Offline')).toBe('Offline');
  });
});

describe('resolvePostAuthTarget', () => {
  it('returns a valid same-origin next path from search params', () => {
    expect(resolvePostAuthTarget({ search: '?next=/vis/w/default', state: { from: '/keys' } })).toBe('/vis/w/default');
    expect(resolvePostAuthTarget({ search: '?next=%2Fworkspaces%3Ftab%3Dkeys' })).toBe('/workspaces?tab=keys');
  });

  it('rejects protocol-relative, backslash, and external next targets', () => {
    expect(resolvePostAuthTarget({ search: '?next=//evil.com', state: { from: '/dashboard' } })).toBe('/dashboard');
    expect(resolvePostAuthTarget({ search: '?next=/\\evil.com' })).toBe('/');
    expect(resolvePostAuthTarget({ search: '?next=https://evil.com' })).toBe('/');
  });

  it('falls back to location.state.from or root when next is absent or location is missing', () => {
    expect(resolvePostAuthTarget({ search: '', state: { from: '/settings' } })).toBe('/settings');
    expect(resolvePostAuthTarget({ search: '' })).toBe('/');
    expect(resolvePostAuthTarget(null)).toBe('/');
  });
});

describe('redirectAfterAuth', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('uses full browser navigation for proxied /vis/ paths', () => {
    const assign = vi.fn();
    const originalLocation = window.location;
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...originalLocation, assign },
    });
    const navigate = vi.fn();

    try {
      redirectAfterAuth('/vis/w/main/env', navigate);
      expect(assign).toHaveBeenCalledWith('/vis/w/main/env');
      expect(navigate).not.toHaveBeenCalled();
    } finally {
      Object.defineProperty(window, 'location', {
        configurable: true,
        value: originalLocation,
      });
    }
  });

  it('uses client-side navigate with replace for internal SPA routes and non-string/empty targets', () => {
    const navigate = vi.fn();
    redirectAfterAuth('/workspaces', navigate);
    expect(navigate).toHaveBeenCalledWith('/workspaces', { replace: true });

    navigate.mockClear();
    redirectAfterAuth(null, navigate);
    expect(navigate).toHaveBeenCalledWith('/', { replace: true });

    navigate.mockClear();
    redirectAfterAuth(-1, navigate);
    expect(navigate).toHaveBeenCalledWith('/', { replace: true });

    navigate.mockClear();
    redirectAfterAuth('   ', navigate);
    expect(navigate).toHaveBeenCalledWith('/', { replace: true });
  });
});

describe('resolveExpiresAt', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('returns null for the none preset', () => {
    expect(resolveExpiresAt('none')).toBeNull();
  });

  it('computes an ISO timestamp for numeric day presets', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-06-01T12:00:00.000Z'));
    expect(resolveExpiresAt('7')).toBe('2026-06-08T12:00:00.000Z');
    expect(resolveExpiresAt('30')).toBe('2026-07-01T12:00:00.000Z');
  });

  it('returns ISO timestamp for valid custom dates and null for empty or invalid values', () => {
    expect(resolveExpiresAt('custom', '2026-12-31T00:00:00.000Z')).toBe('2026-12-31T00:00:00.000Z');
    expect(resolveExpiresAt('custom', '')).toBeNull();
    expect(resolveExpiresAt('custom', 'not-a-date')).toBeNull();
  });

  it('returns null instead of throwing on invalid or whitespace-only presets', () => {
    expect(resolveExpiresAt('')).toBeNull();
    expect(resolveExpiresAt('   ')).toBeNull();
    expect(resolveExpiresAt('\t\n')).toBeNull();
    expect(resolveExpiresAt(null)).toBeNull();
    expect(resolveExpiresAt(undefined)).toBeNull();
    expect(resolveExpiresAt(true)).toBeNull();
    expect(resolveExpiresAt('invalid')).toBeNull();
    expect(resolveExpiresAt('7days')).toBeNull();
  });
});

describe('describeExpiry', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('returns Never expires when expiresAt is absent', () => {
    expect(describeExpiry(null)).toEqual({ text: 'Never expires', isExpired: false });
    expect(describeExpiry(undefined)).toEqual({ text: 'Never expires', isExpired: false });
  });

  it('reports expired and active timestamps accurately', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-06-15T12:00:00.000Z'));

    const past = new Date('2026-06-01T12:00:00.000Z');
    expect(describeExpiry(past.toISOString())).toEqual({
      text: `Expired ${past.toLocaleDateString()}`,
      isExpired: true,
    });

    const future = new Date('2026-07-01T12:00:00.000Z');
    expect(describeExpiry(future.toISOString())).toEqual({
      text: `Expires ${future.toLocaleDateString()}`,
      isExpired: false,
    });
  });

  it('handles invalid expiration timestamps gracefully', () => {
    expect(describeExpiry('not-a-valid-date')).toEqual({
      text: 'Unknown expiration',
      isExpired: false,
    });
  });
});
