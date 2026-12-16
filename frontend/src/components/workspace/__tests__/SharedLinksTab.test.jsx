/* Copyright 2017-present, The Visdom Authors */

import { render, screen, waitFor } from '@testing-library/react';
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

  it('keeps newly created share links accessible alongside an initial load error', async () => {
    const user = userEvent.setup();
    mocks.api.get.mockRejectedValueOnce({
      response: { data: { detail: 'Could not list existing links' } },
    });
    mocks.api.post.mockResolvedValueOnce({
      data: { id: 'created-link', role: 'member', expires_at: null, has_password: false, invite_email: null },
    });

    render(<SharedLinksTab workspaceId="ws-1" isAdmin />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not list existing links');

    await user.click(screen.getByRole('button', { name: 'Generate Link' }));

    expect(await screen.findByText(/\/share\/created-link/)).toBeInTheDocument();
    expect(screen.getByTitle('Copy link')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Could not list existing links');
  });

  it('ignores a stale workspace fetch failure after switching workspaces', async () => {
    let rejectFirstWorkspace;
    mocks.api.get.mockImplementationOnce(() => new Promise((_, rej) => { rejectFirstWorkspace = rej; }));
    mocks.api.get.mockResolvedValueOnce({
      data: [{ id: 'ws2-link', role: 'viewer', expires_at: null, has_password: false, invite_email: null }],
    });

    const { rerender } = render(<SharedLinksTab workspaceId="ws-1" isAdmin />);
    rerender(<SharedLinksTab workspaceId="ws-2" isAdmin />);

    expect(await screen.findByText(/\/share\/ws2-link/)).toBeInTheDocument();

    rejectFirstWorkspace({ response: { data: { detail: 'Old workspace error' } } });
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    expect(screen.getByText(/\/share\/ws2-link/)).toBeInTheDocument();
  });

  it('completes loading when a link is created and revoked while initial fetch is in flight', async () => {
    const user = userEvent.setup();
    let resolveInitial;
    mocks.api.get.mockImplementationOnce(() => new Promise((res) => { resolveInitial = res; }));
    mocks.api.post.mockResolvedValueOnce({
      data: { id: 'created-link', role: 'member', expires_at: null, has_password: false, invite_email: null },
    });
    mocks.confirm.mockResolvedValueOnce(true);
    mocks.api.delete.mockResolvedValueOnce({});

    render(<SharedLinksTab workspaceId="ws-1" isAdmin />);

    await user.click(screen.getByRole('button', { name: 'Generate Link' }));
    expect(await screen.findByText(/\/share\/created-link/)).toBeInTheDocument();

    resolveInitial({
      data: [{ id: 'existing-link', role: 'viewer', expires_at: null, has_password: false, invite_email: null }],
    });
    expect(await screen.findByText(/\/share\/existing-link/)).toBeInTheDocument();
    expect(screen.getByText(/\/share\/created-link/)).toBeInTheDocument();

    await user.click(screen.getAllByTitle('Revoke link')[1]);
    await waitFor(() => expect(screen.queryByText(/\/share\/created-link/)).not.toBeInTheDocument());
    expect(screen.queryByText('Loading shared links...')).not.toBeInTheDocument();
  });

  it('clears previous workspace links on workspace switch and isolates cross-workspace revoke completion', async () => {
    const user = userEvent.setup();
    let resolveRevoke;
    let resolveWorkspace2;
    mocks.api.get.mockResolvedValueOnce({
      data: [{ id: 'ws1-link', role: 'viewer', expires_at: null, has_password: false, invite_email: null }],
    });
    mocks.confirm.mockResolvedValueOnce(true);
    mocks.api.delete.mockImplementationOnce(() => new Promise((res) => { resolveRevoke = res; }));
    mocks.api.get.mockImplementationOnce(() => new Promise((res) => { resolveWorkspace2 = res; }));

    const { rerender } = render(<SharedLinksTab workspaceId="ws-1" isAdmin />);
    expect(await screen.findByText(/\/share\/ws1-link/)).toBeInTheDocument();

    await user.click(screen.getByTitle('Revoke link'));
    await waitFor(() => expect(mocks.api.delete).toHaveBeenCalledWith('/workspaces/share/ws1-link'));

    rerender(<SharedLinksTab workspaceId="ws-2" isAdmin />);
    expect(screen.getByText('Loading shared links...')).toBeInTheDocument();
    expect(screen.queryByText(/\/share\/ws1-link/)).not.toBeInTheDocument();

    resolveRevoke({});
    await waitFor(() => expect(mocks.toast.success).toHaveBeenCalledWith('Share link revoked.'));

    resolveWorkspace2({
      data: [{ id: 'ws2-link', role: 'admin', expires_at: null, has_password: false, invite_email: null }],
    });
    expect(await screen.findByText(/\/share\/ws2-link/)).toBeInTheDocument();
    expect(screen.queryByText('Loading shared links...')).not.toBeInTheDocument();
  });

  it('hides previous workspace links when switching to a workspace whose fetch fails', async () => {
    const user = userEvent.setup();
    mocks.api.get.mockResolvedValueOnce({
      data: [{ id: 'ws1-link', role: 'viewer', expires_at: null, has_password: false, invite_email: null }],
    });
    mocks.api.get.mockRejectedValueOnce({
      response: { data: { detail: 'Workspace 2 links failed' } },
    });
    mocks.api.get.mockResolvedValueOnce({
      data: [{ id: 'ws2-link', role: 'admin', expires_at: null, has_password: false, invite_email: null }],
    });

    const { rerender } = render(<SharedLinksTab workspaceId="ws-1" isAdmin />);
    expect(await screen.findByText(/\/share\/ws1-link/)).toBeInTheDocument();

    rerender(<SharedLinksTab workspaceId="ws-2" isAdmin />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Workspace 2 links failed');
    expect(screen.queryByText(/\/share\/ws1-link/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/\/share\/ws2-link/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('ignores an older request failing after a newer refresh succeeds for the same workspace', async () => {
    const user = userEvent.setup();
    let rejectFirstFetch;
    let resolveSecondFetch;
    mocks.api.get.mockImplementationOnce(() => new Promise((_, rej) => { rejectFirstFetch = rej; }));
    mocks.api.post.mockResolvedValueOnce({
      data: { id: 'created-link', role: 'member', expires_at: null, has_password: false, invite_email: null },
    });
    mocks.api.get.mockImplementationOnce(() => new Promise((res) => { resolveSecondFetch = res; }));
    mocks.api.get.mockResolvedValueOnce({
      data: [{ id: 'ws1-fresh-link', role: 'member', expires_at: null, has_password: false, invite_email: null }],
    });

    const { rerender } = render(<SharedLinksTab workspaceId="ws-1" isAdmin />);
    await user.click(screen.getByRole('button', { name: 'Generate Link' }));
    expect(await screen.findByText(/\/share\/created-link/)).toBeInTheDocument();

    rerender(<SharedLinksTab workspaceId="ws-2" isAdmin />);
    rerender(<SharedLinksTab workspaceId="ws-1" isAdmin />);

    expect(await screen.findByText(/\/share\/ws1-fresh-link/)).toBeInTheDocument();

    rejectFirstFetch({ response: { data: { detail: 'Stale ws-1 error' } } });
    resolveSecondFetch({
      data: [{ id: 'ws2-stale-link', role: 'viewer', expires_at: null, has_password: false, invite_email: null }],
    });

    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    expect(screen.getByText(/\/share\/ws1-fresh-link/)).toBeInTheDocument();
    expect(screen.queryByText(/\/share\/ws2-stale-link/)).not.toBeInTheDocument();
  });

  it('isolates link creation started in workspace A when switching to workspace B', async () => {
    const user = userEvent.setup();
    let resolveCreate;
    let resolveWorkspace2;
    mocks.api.get.mockResolvedValueOnce({
      data: [{ id: 'ws1-link', role: 'viewer', expires_at: null, has_password: false, invite_email: null }],
    });
    mocks.api.post.mockImplementationOnce(() => new Promise((res) => { resolveCreate = res; }));
    mocks.api.get.mockImplementationOnce(() => new Promise((res) => { resolveWorkspace2 = res; }));

    const { rerender } = render(<SharedLinksTab workspaceId="ws-1" isAdmin />);
    expect(await screen.findByText(/\/share\/ws1-link/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Generate Link' }));
    expect(screen.getByRole('button', { name: 'Generating...' })).toBeDisabled();

    rerender(<SharedLinksTab workspaceId="ws-2" isAdmin />);
    expect(screen.getByText('Loading shared links...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Generate Link' })).toBeEnabled();

    resolveCreate({
      data: { id: 'ws1-created', role: 'member', expires_at: null, has_password: false, invite_email: null },
    });
    await waitFor(() => expect(mocks.toast.success).toHaveBeenCalledWith('Share link generated.'));

    expect(screen.queryByText(/\/share\/ws1-created/)).not.toBeInTheDocument();
    expect(screen.getByText('Loading shared links...')).toBeInTheDocument();

    resolveWorkspace2({
      data: [{ id: 'ws2-link', role: 'admin', expires_at: null, has_password: false, invite_email: null }],
    });
    expect(await screen.findByText(/\/share\/ws2-link/)).toBeInTheDocument();
    expect(screen.queryByText(/\/share\/ws1-created/)).not.toBeInTheDocument();
  });

  it('finishes loading when a newly created link is revoked before the initial fetch settles', async () => {
    const user = userEvent.setup();
    let resolveInitial;
    mocks.api.get.mockImplementationOnce(() => new Promise((res) => { resolveInitial = res; }));
    mocks.api.post.mockResolvedValueOnce({
      data: { id: 'created-link', role: 'member', expires_at: null, has_password: false, invite_email: null },
    });
    mocks.confirm.mockResolvedValueOnce(true);
    mocks.api.delete.mockResolvedValueOnce({});

    render(<SharedLinksTab workspaceId="ws-1" isAdmin />);

    await user.click(screen.getByRole('button', { name: 'Generate Link' }));
    expect(await screen.findByText(/\/share\/created-link/)).toBeInTheDocument();

    await user.click(screen.getByTitle('Revoke link'));
    await waitFor(() => expect(screen.queryByText(/\/share\/created-link/)).not.toBeInTheDocument());
    expect(screen.getByText('Loading shared links...')).toBeInTheDocument();

    resolveInitial({ data: [] });
    expect(await screen.findByText('No active share links for this workspace.')).toBeInTheDocument();
    expect(screen.queryByText('Loading shared links...')).not.toBeInTheDocument();
  });

  it('preserves existing links during same-workspace refresh and retry failures', async () => {
    const user = userEvent.setup();
    let rejectFirstRetry;
    mocks.api.get.mockRejectedValueOnce({
      response: { data: { detail: 'Initial error' } },
    });
    mocks.api.post.mockResolvedValueOnce({
      data: { id: 'created-link', role: 'member', expires_at: null, has_password: false, invite_email: null },
    });
    mocks.api.get.mockImplementationOnce(() => new Promise((_, rej) => { rejectFirstRetry = rej; }));
    mocks.api.get.mockResolvedValueOnce({
      data: [
        { id: 'existing-link', role: 'viewer', expires_at: null, has_password: false, invite_email: null },
        { id: 'created-link', role: 'member', expires_at: null, has_password: false, invite_email: null },
      ],
    });

    render(<SharedLinksTab workspaceId="ws-1" isAdmin />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Initial error');

    await user.click(screen.getByRole('button', { name: 'Generate Link' }));
    expect(await screen.findByText(/\/share\/created-link/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(screen.getByText(/\/share\/created-link/)).toBeInTheDocument();
    expect(screen.queryByText('Loading shared links...')).not.toBeInTheDocument();

    rejectFirstRetry({ response: { data: { detail: 'Retry failed' } } });
    expect(await screen.findByRole('alert')).toHaveTextContent('Retry failed');
    expect(screen.getByText(/\/share\/created-link/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/\/share\/existing-link/)).toBeInTheDocument();
    expect(screen.getByText(/\/share\/created-link/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
