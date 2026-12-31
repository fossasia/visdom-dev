/* Copyright 2017-present, The Visdom Authors */

import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn() },
  copyToClipboard: vi.fn(),
}));

vi.mock('../../toast/useToast', () => ({ useToast: () => mocks.toast }));
vi.mock('../../../utils/clipboard', () => ({ copyToClipboard: mocks.copyToClipboard }));

import QuickStart from '../QuickStart';
import { CLIENT_INSTALL, KEY_PLACEHOLDER, plotSnippet } from '../../../utils/quickstart';

describe('QuickStart', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  describe('what it shows', () => {
    it('shows the lead, install command, placeholder plot snippet, and key note by default', () => {
      render(<QuickStart workspace="team-alpha" />);

      expect(screen.getByText(/A key on its own does nothing/)).toBeInTheDocument();
      expect(screen.getByText('1. Install the client')).toBeInTheDocument();
      expect(screen.getByText(CLIENT_INSTALL)).toBeInTheDocument();
      expect(screen.getByText('2. Send a plot')).toBeInTheDocument();
      expect(screen.getByText((_, node) => node?.tagName === 'PRE' && node.textContent === plotSnippet({ workspace: 'team-alpha' }))).toBeInTheDocument();
      expect(screen.getByText(/Paste your own key in place of the placeholder/)).toBeInTheDocument();
      expect(screen.getByText(new RegExp(KEY_PLACEHOLDER.replace('.', '\\.')))).toBeInTheDocument();
    });

    it('hides the lead when compact and hides the placeholder note when an apiKey is provided', () => {
      render(<QuickStart apiKey="visdom_live_secret" workspace="team-alpha" compact />);

      expect(screen.queryByText(/A key on its own does nothing/)).not.toBeInTheDocument();
      expect(screen.queryByText(/Paste your own key in place of the placeholder/)).not.toBeInTheDocument();
      expect(screen.getByText(/api_key="visdom_live_secret"/)).toBeInTheDocument();
      expect(screen.getByText(/workspace="team-alpha"/)).toBeInTheDocument();
    });

    it('falls back to the default workspace placeholder when workspace is omitted', () => {
      render(<QuickStart />);

      expect(screen.getByText(/workspace="your-workspace"/)).toBeInTheDocument();
    });
  });

  describe('what its copy buttons do', () => {
    it('copies the install command and shows a success toast', async () => {
      const user = userEvent.setup();
      mocks.copyToClipboard.mockResolvedValueOnce(true);
      render(<QuickStart workspace="team-alpha" />);

      await user.click(screen.getByRole('button', { name: 'Copy the install command' }));

      expect(mocks.copyToClipboard).toHaveBeenCalledExactlyOnceWith(CLIENT_INSTALL);
      expect(mocks.toast.success).toHaveBeenCalledWith('Copied the install command.');
      expect(mocks.toast.error).not.toHaveBeenCalled();
    });

    it('copies the generated plot snippet and shows a success toast', async () => {
      const user = userEvent.setup();
      mocks.copyToClipboard.mockResolvedValueOnce(true);
      render(<QuickStart apiKey="visdom_live_secret" workspace="team-alpha" />);

      await user.click(screen.getByRole('button', { name: 'Copy the example' }));

      expect(mocks.copyToClipboard).toHaveBeenCalledExactlyOnceWith(
        plotSnippet({ apiKey: 'visdom_live_secret', workspace: 'team-alpha' })
      );
      expect(mocks.toast.success).toHaveBeenCalledWith('Copied the example.');
    });

    it('resets the copied state after 2 seconds and clears pending timers on re-copy and unmount', async () => {
      vi.useFakeTimers();
      mocks.copyToClipboard.mockResolvedValue(true);
      const { unmount } = render(<QuickStart workspace="team-alpha" />);

      const installBtn = screen.getByRole('button', { name: 'Copy the install command' });
      const initialSvg = installBtn.innerHTML;

      await act(async () => {
        fireEvent.click(installBtn);
      });
      const copiedSvg = installBtn.innerHTML;
      expect(copiedSvg).not.toBe(initialSvg);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1500);
      });
      expect(installBtn.innerHTML).toBe(copiedSvg);

      // Re-clicking extends the 2000ms timer from the second click.
      await act(async () => {
        fireEvent.click(installBtn);
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
      expect(installBtn.innerHTML).toBe(copiedSvg);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
      expect(installBtn.innerHTML).toBe(initialSvg);

      // Trigger another timer, then unmount before it fires to verify cleanup.
      await act(async () => {
        fireEvent.click(installBtn);
      });
      expect(vi.getTimerCount()).toBe(1);
      unmount();
      expect(vi.getTimerCount()).toBe(0);
    });

    it('reports an error toast and keeps the uncopied state when copying fails', async () => {
      const user = userEvent.setup();
      mocks.copyToClipboard.mockResolvedValueOnce(false);
      render(<QuickStart workspace="team-alpha" />);

      const exampleBtn = screen.getByRole('button', { name: 'Copy the example' });
      const initialSvg = exampleBtn.innerHTML;

      await user.click(exampleBtn);

      expect(mocks.toast.error).toHaveBeenCalledWith('Could not copy the example.');
      expect(mocks.toast.success).not.toHaveBeenCalled();
      expect(exampleBtn.innerHTML).toBe(initialSvg);
    });
  });
});
