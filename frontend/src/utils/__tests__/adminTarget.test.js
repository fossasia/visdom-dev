/* Copyright 2017-present, The Visdom Authors */

import { describe, expect, it, vi } from 'vitest';

import { isAdminTarget, redirectAfterAuth, resolvePostAuthTarget } from '../helpers';

describe('isAdminTarget', () => {
  it('recognises console pages with a query or fragment', () => {
    expect(isAdminTarget('/admin')).toBe(true);
    expect(isAdminTarget('/admin?page=2')).toBe(true);
    expect(isAdminTarget('/admin#top')).toBe(true);
    expect(isAdminTarget('/admin/user/list?page=2')).toBe(true);
  });

  it('leaves other pages alone', () => {
    expect(isAdminTarget('/administrator')).toBe(false);
    expect(isAdminTarget('/')).toBe(false);
    expect(isAdminTarget('/workspaces?next=/admin/')).toBe(false);
  });

  it('matches the page a browser reaches after resolving path segments', () => {
    expect(isAdminTarget('/account/../admin/user/list?tab=roles#staff')).toBe(true);
    expect(isAdminTarget('/admin/../')).toBe(false);
  });
});

describe('resolvePostAuthTarget', () => {
  it('keeps the query and fragment on a resolved bookmark', () => {
    const next = '/account/../admin/user/list?tab=roles#staff';
    expect(resolvePostAuthTarget({ search: '?' + new URLSearchParams({ next }) }))
      .toBe('/admin/user/list?tab=roles#staff');
  });

  it('keeps the fragment in an explicit target', () => {
    expect(resolvePostAuthTarget({
      search: '?next=%2Fadmin%3Fpage%3D2%23roles',
      hash: '#other',
      state: { from: '/' },
    })).toBe('/admin?page=2#roles');
  });

  it('uses a local router destination when the query has no local target', () => {
    expect(resolvePostAuthTarget({
      search: '?next=https%3A%2F%2Fexample.org%2F',
      state: { from: '/share/invite' },
    })).toBe('/share/invite');
    expect(resolvePostAuthTarget({ state: { from: 'https://example.org/' } })).toBe('/');
  });
});

it('opens a resolved dashboard destination with the dashboard router', () => {
  const navigate = vi.fn();
  redirectAfterAuth('/admin/../?view=all#plans', navigate);
  expect(navigate).toHaveBeenCalledWith('/?view=all#plans', { replace: true });
});
