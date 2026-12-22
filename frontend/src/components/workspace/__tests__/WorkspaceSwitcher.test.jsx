/* Copyright 2017-present, The Visdom Authors */
import { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import WorkspaceSwitcher from '../WorkspaceSwitcher';

const mocks = vi.hoisted(() => ({
  api: { patch: vi.fn() },
  auth: { user: { id: 'user-1' } },
  invalidate: vi.fn(),
  toast: { error: vi.fn(), success: vi.fn() },
}));

vi.mock('../../../context/AuthContext', () => ({
  api: mocks.api,
  useAuth: () => mocks.auth,
}));

vi.mock('../../../utils/requestCache', () => ({
  invalidate: mocks.invalidate,
}));

vi.mock('../../toast/useToast', () => ({
  useToast: () => mocks.toast,
}));

const WORKSPACES = [
  { id: 'ws-1', name: 'Alpha Team', slug: 'alpha-team', starred: true },
  { id: 'ws-2', name: 'Beta Lab', slug: 'beta-lab', starred: false },
];

const SwitcherHarness = ({ onWorkspaceUpdatedSpy }) => {
  const [workspaces, setWorkspaces] = useState(WORKSPACES);
  const [active, setActive] = useState(WORKSPACES[0]);

  const handleUpdated = (updated) => {
    onWorkspaceUpdatedSpy?.(updated);
    setWorkspaces((prev) => prev.map((ws) => (ws.id === updated.id ? updated : ws)));
    setActive((prev) => (prev?.id === updated.id ? updated : prev));
  };

  return (
    <WorkspaceSwitcher
      workspaces={workspaces}
      activeWorkspace={active}
      onSwitch={setActive}
      onCreated={(ws) => setWorkspaces((prev) => [...prev, ws])}
      onWorkspaceUpdated={handleUpdated}
    />
  );
};

describe('WorkspaceSwitcher', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it('identifies the workspace picker as a dialog and reflects its open state on the trigger', async () => {
    const user = userEvent.setup();
    render(<SwitcherHarness />);

    const trigger = screen.getByRole('button', { name: 'Alpha Team' });
    expect(trigger).toHaveAttribute('aria-haspopup', 'dialog');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');

    await user.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');

    await user.click(screen.getByRole('button', { name: 'Close' }));
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
  });

  it('preserves pending star state across closing and reopening the picker and blocks duplicate saves', async () => {
    const user = userEvent.setup();
    let resolvePatch;
    mocks.api.patch.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolvePatch = resolve;
        })
    );
    const onUpdated = vi.fn();
    render(<SwitcherHarness onWorkspaceUpdatedSpy={onUpdated} />);

    await user.click(screen.getByRole('button', { name: 'Alpha Team' }));
    const betaStar = screen.getByRole('button', { name: 'Star Beta Lab' });
    await user.click(betaStar);

    expect(mocks.api.patch).toHaveBeenCalledTimes(1);
    expect(mocks.api.patch).toHaveBeenCalledWith('/workspaces/ws-2/star', { starred: true });
    expect(betaStar).toHaveAttribute('aria-disabled', 'true');

    await user.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByText('Select a workspace')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Alpha Team' }));
    const reopenedBetaStar = screen.getByRole('button', { name: 'Star Beta Lab' });
    expect(reopenedBetaStar).not.toBeDisabled();
    expect(reopenedBetaStar).toHaveAttribute('aria-disabled', 'true');

    await user.click(reopenedBetaStar);
    reopenedBetaStar.focus();
    await user.keyboard('{Enter}');
    expect(mocks.api.patch).toHaveBeenCalledTimes(1);

    const updatedBeta = { ...WORKSPACES[1], starred: true };
    resolvePatch({ data: updatedBeta });

    await waitFor(() => expect(onUpdated).toHaveBeenCalledWith(updatedBeta));
    expect(mocks.invalidate).toHaveBeenCalledWith('/workspaces');
    const unstarBeta = screen.getByRole('button', { name: 'Unstar Beta Lab' });
    expect(unstarBeta).not.toHaveAttribute('aria-disabled');
    expect(unstarBeta).toHaveAttribute('aria-pressed', 'true');
  });

  it('keeps keyboard focus on the star button during and after a failed save so Space can retry', async () => {
    const user = userEvent.setup();
    let rejectFirst;
    mocks.api.patch.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectFirst = reject;
        })
    );
    const onUpdated = vi.fn();
    render(<SwitcherHarness onWorkspaceUpdatedSpy={onUpdated} />);

    await user.click(screen.getByRole('button', { name: 'Alpha Team' }));
    const betaStar = screen.getByRole('button', { name: 'Star Beta Lab' });
    betaStar.focus();
    expect(betaStar).toHaveFocus();

    await user.keyboard('{Enter}');
    expect(betaStar).toHaveAttribute('aria-disabled', 'true');
    expect(betaStar).toHaveFocus();

    rejectFirst({ response: { data: { detail: 'Temporary server error' } } });
    await waitFor(() => expect(mocks.toast.error).toHaveBeenCalledWith('Temporary server error'));
    expect(betaStar).not.toHaveAttribute('aria-disabled');
    expect(betaStar).toHaveFocus();
    expect(onUpdated).not.toHaveBeenCalled();

    const updatedBeta = { ...WORKSPACES[1], starred: true };
    mocks.api.patch.mockResolvedValueOnce({ data: updatedBeta });
    await user.keyboard(' ');

    await waitFor(() => expect(mocks.api.patch).toHaveBeenCalledTimes(2));
    expect(onUpdated).toHaveBeenCalledWith(updatedBeta);
    const unstarBeta = screen.getByRole('button', { name: 'Unstar Beta Lab' });
    expect(unstarBeta).toHaveAttribute('aria-pressed', 'true');
    expect(unstarBeta).toHaveFocus();
  });

  it('guards synchronous duplicate star triggers and shows fallback error on unexpected failure', async () => {
    const user = userEvent.setup();
    let resolvePatch;
    mocks.api.patch.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolvePatch = resolve;
        })
    );
    const onUpdated = vi.fn();
    render(<SwitcherHarness onWorkspaceUpdatedSpy={onUpdated} />);

    await user.click(screen.getByRole('button', { name: 'Alpha Team' }));
    const betaStar = screen.getByRole('button', { name: 'Star Beta Lab' });
    fireEvent.click(betaStar);
    fireEvent.click(betaStar);

    expect(mocks.api.patch).toHaveBeenCalledTimes(1);

    resolvePatch({ data: { ...WORKSPACES[1], starred: true } });
    await waitFor(() => expect(onUpdated).toHaveBeenCalledTimes(1));

    mocks.api.patch.mockRejectedValueOnce({});
    await user.click(screen.getByRole('button', { name: 'Unstar Alpha Team' }));

    await waitFor(() =>
      expect(mocks.toast.error).toHaveBeenCalledWith('Failed to update starred workspace.')
    );
  });
});
