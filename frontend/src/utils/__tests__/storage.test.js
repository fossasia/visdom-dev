/* Copyright 2017-present, The Visdom Authors */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { clearAppStorage, readScoped, writeScoped } from '../storage';

describe('storage', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe('readScoped and writeScoped', () => {
    it('returns the fallback when userId is missing or key is unset', () => {
      writeScoped('tab', '', 'billing');
      writeScoped('tab', null, 'billing');

      expect(readScoped('tab', '', 'workspaces')).toBe('workspaces');
      expect(readScoped('tab', null, 'workspaces')).toBe('workspaces');
      expect(readScoped('tab', 'user-1', 'workspaces')).toBe('workspaces');
      expect(window.sessionStorage.length).toBe(0);
    });

    it('stores and reads JSON values scoped per user', () => {
      const recent = [{ id: 'ws-1', timestamp: 12345 }];
      writeScoped('active-tab', 'user-1', 'members');
      writeScoped('active-tab', 'user-2', 'billing');
      writeScoped('recent', 'user-1', recent);

      expect(readScoped('active-tab', 'user-1')).toBe('members');
      expect(readScoped('active-tab', 'user-2')).toBe('billing');
      expect(readScoped('recent', 'user-1')).toEqual(recent);
      expect(window.sessionStorage.getItem('visdom:user-1:active-tab')).toBe('"members"');
    });

    it('preserves falsy JSON values instead of falling back', () => {
      writeScoped('flag', 'user-1', false);
      writeScoped('count', 'user-1', 0);

      expect(readScoped('flag', 'user-1', true)).toBe(false);
      expect(readScoped('count', 'user-1', 99)).toBe(0);
    });

    it('returns the fallback when stored JSON is malformed', () => {
      window.sessionStorage.setItem('visdom:user-1:active-tab', '{bad-json');

      expect(readScoped('active-tab', 'user-1', 'workspaces')).toBe('workspaces');
    });

    it('swallows storage errors when sessionStorage throws', () => {
      vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
        throw new Error('quota exceeded');
      });
      vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
        throw new Error('storage blocked');
      });

      expect(() => writeScoped('active-tab', 'user-1', 'usage')).not.toThrow();
      expect(readScoped('active-tab', 'user-1', 'fallback')).toBe('fallback');
    });

    it('returns the fallback when accessing window.sessionStorage throws', () => {
      const descriptor = Object.getOwnPropertyDescriptor(window, 'sessionStorage');
      Object.defineProperty(window, 'sessionStorage', {
        configurable: true,
        get() {
          throw new Error('denied');
        },
      });

      try {
        expect(() => writeScoped('active-tab', 'user-1', 'usage')).not.toThrow();
        expect(readScoped('active-tab', 'user-1', 'fallback')).toBe('fallback');
      } finally {
        if (descriptor) {
          Object.defineProperty(window, 'sessionStorage', descriptor);
        }
      }
    });
  });

  describe('clearAppStorage', () => {
    it('removes visdom keys from sessionStorage and localStorage while keeping unrelated keys', () => {
      window.sessionStorage.setItem('visdom:user-1:active-tab', '"members"');
      window.sessionStorage.setItem('other-session-key', 'keep-me');
      window.localStorage.setItem('visdom:legacy', '1');
      window.localStorage.setItem('visdom-theme', 'classic');
      window.localStorage.setItem('unrelated-pref', 'stay');

      clearAppStorage();

      expect(window.sessionStorage.getItem('visdom:user-1:active-tab')).toBeNull();
      expect(window.sessionStorage.getItem('other-session-key')).toBe('keep-me');
      expect(window.localStorage.getItem('visdom:legacy')).toBeNull();
      expect(window.localStorage.getItem('visdom-theme')).toBeNull();
      expect(window.localStorage.getItem('unrelated-pref')).toBe('stay');
    });

    it('does not throw when storage removal fails', () => {
      window.sessionStorage.setItem('visdom:user-1:active-tab', '"members"');
      vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
        throw new Error('read-only');
      });

      expect(() => clearAppStorage()).not.toThrow();
    });
  });
});
