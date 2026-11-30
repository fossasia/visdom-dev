/* Copyright 2017-present, The Visdom Authors */

import { describe, expect, it } from 'vitest';

import { isAdminTarget } from '../helpers';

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
});
