/* Copyright 2017-present, The Visdom Authors
 * SPDX-License-Identifier: Apache-2.0
 */
import { afterEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DashboardSidebar from '../DashboardSidebar';

const preference = 'visdom:sidebar-pinned';
const toggle = () => screen.getByRole('button', { name: 'Pin sidebar' });

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.removeItem(preference);
});

it('starts pinned and shares the pin setting with the staff console across page loads', async () => {
  const user = userEvent.setup();
  const { unmount } = render(<DashboardSidebar />);
  expect(toggle()).toHaveAttribute('aria-pressed', 'true');
  await user.click(toggle());
  expect(localStorage.getItem(preference)).toBe('false');
  unmount();
  render(<DashboardSidebar />);
  expect(toggle()).toHaveAttribute('aria-pressed', 'false');
  localStorage.setItem(preference, 'true');
  fireEvent(window, new StorageEvent('storage', { key: preference }));
  expect(toggle()).toHaveAttribute('aria-pressed', 'true');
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
