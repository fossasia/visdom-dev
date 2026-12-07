/* Copyright 2017-present, The Visdom Authors */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
  confirm: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
  copyToClipboard: vi.fn(),
}));

vi.mock('../../../context/AuthContext', () => ({ api: mocks.api }));
vi.mock('../../../context/ConfirmContext', () => ({ useConfirm: () => mocks.confirm }));
vi.mock('../../toast/useToast', () => ({ useToast: () => mocks.toast }));
vi.mock('../../../utils/clipboard', () => ({
  copyToClipboard: mocks.copyToClipboard,
}));

import SharedLinksTab from '../SharedLinksTab';
import { clearRequestCache } from '../../../utils/requestCache';

describe('SharedLinksTab initial fetch errors', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.api.get.mockReset();
    clearRequestCache();
  });

  it('shows an inline error with retry instead of the empty state when initial fetch fails', async () => {
    const user = userEvent.setup();
    mocks.api.get.mockRejectedValueOnce({
      response: { data: { detail: 'Failed to fetch share links' } },
    });
    mocks.api.get.mockResolvedValueOnce({
      data: [{ id: 'link-1', role: 'viewer', expires_at: null, has_password: false, invite_email: null }],
    });

    render(<SharedLinksTab workspaceId="ws-1" isAdmin />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Failed to fetch share links');
    expect(screen.queryByText('No active share links for this workspace.')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Retry' }));

    expect(await screen.findByText(/\/share\/link-1/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
