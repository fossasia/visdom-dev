/* Copyright 2017-present, The Visdom Authors
 * SPDX-License-Identifier: Apache-2.0
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { runInNewContext } from 'node:vm';
import { useLayoutEffect } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DashboardSidebar from '../DashboardSidebar';
import { clearAppStorage } from '../../utils/storage';

const preference = 'visdom.ui.sidebar-pinned';
const toggle = () => screen.getByRole('button', { name: 'Pin sidebar' });

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.removeItem(preference);
});

it('starts pinned and retains the browser preference across sign-out and sign-in', async () => {
  const user = userEvent.setup();
  const { unmount } = render(<DashboardSidebar />);
  expect(toggle()).toHaveAttribute('aria-pressed', 'true');
  await user.click(toggle());
  expect(localStorage.getItem(preference)).toBe('false');
  unmount();
  clearAppStorage();
  render(<DashboardSidebar />);
  expect(toggle()).toHaveAttribute('aria-pressed', 'false');
  localStorage.setItem(preference, 'true');
  fireEvent(window, new StorageEvent('storage', { key: preference }));
  expect(toggle()).toHaveAttribute('aria-pressed', 'true');
});

it('picks up changes made after the first render but before the listener is ready', () => {
  function OtherTab() {
    useLayoutEffect(() => {
      localStorage.setItem(preference, 'false');
    }, []);
    return null;
  }
  render(<DashboardSidebar><OtherTab /></DashboardSidebar>);
  expect(toggle()).toHaveAttribute('aria-pressed', 'false');
});

it('shares pin changes in both directions with the staff sidebar', async () => {
  const user = userEvent.setup();
  render(<DashboardSidebar />);

  // Run the staff template's own script in a separate tab with shared storage.
  const template = resolve(import.meta.dirname, '../../../../gateway/app/admin/templates/sqladmin/layout.html');
  const staffLayout = readFileSync(template, 'utf8');
  const staff = new DOMParser().parseFromString(staffLayout, 'text/html');
  const staffWindow = new EventTarget();
  const shell = staff.querySelector('.ap-shell');
  const button = staff.querySelector('.ap-sidebar-pin');
  const script = shell.querySelector('script');
  Object.defineProperty(staff, 'currentScript', { value: script });
  runInNewContext(script.textContent, { document: staff, window: staffWindow, localStorage });
  staff.dispatchEvent(new Event('DOMContentLoaded'));
  expect(shell.dataset.pinned).toBe('true');

  // Browsers send a storage event to the other tab after each write.
  button.click();
  expect(shell.dataset.pinned).toBe('false');
  expect(button.getAttribute('aria-pressed')).toBe('false');
  fireEvent(window, new StorageEvent('storage', { key: preference }));
  expect(toggle()).toHaveAttribute('aria-pressed', 'false');

  await user.click(toggle());
  staffWindow.dispatchEvent(new StorageEvent('storage', { key: preference }));
  expect(shell.dataset.pinned).toBe('true');
  expect(button.getAttribute('aria-pressed')).toBe('true');
});

it('lets the next keyboard focus reopen a dismissed rail without pinning it', async () => {
  const user = userEvent.setup();
  render(<DashboardSidebar><button>Workspaces</button></DashboardSidebar>);
  await user.click(toggle());
  const side = screen.getByRole('complementary');
  expect(side).toHaveAttribute('data-dismissed', 'true');
  await user.tab();
  expect(screen.getByRole('link', { name: 'Visdom home' })).toHaveFocus();
  expect(side).toHaveAttribute('data-dismissed', 'false');
  await user.keyboard('{Escape}');
  // Shrinking the overlay can move its right edge past a stationary pointer.
  fireEvent.pointerLeave(side);
  expect(side).toHaveAttribute('data-dismissed', 'true');
  await user.tab();
  expect(screen.getByText('Workspaces')).toHaveFocus();
  expect(side).toHaveAttribute('data-dismissed', 'false');
  expect(toggle()).toHaveAttribute('aria-pressed', 'false');
});

it('allows another hover after the pointer leaves and re-enters the rail', async () => {
  const user = userEvent.setup();
  render(<DashboardSidebar />);
  const side = screen.getByRole('complementary');
  await user.click(toggle());
  expect(side).toHaveAttribute('data-dismissed', 'true');
  await user.unhover(toggle());
  await user.hover(side);
  expect(side).toHaveAttribute('data-dismissed', 'false');
  expect(toggle()).toHaveAttribute('aria-pressed', 'false');
});

it('keeps the toggle usable when storage is blocked', async () => {
  const blocked = () => { throw new DOMException('Blocked', 'SecurityError'); };
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked);
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked);
  render(<DashboardSidebar />);
  fireEvent.click(toggle());
  expect(toggle()).toHaveAttribute('aria-pressed', 'false');
  fireEvent.click(toggle());
  expect(toggle()).toHaveAttribute('aria-pressed', 'true');
});
