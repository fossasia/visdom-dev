/* Copyright 2017-present, The Visdom Authors */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SelectWorkspaceModal from '../SelectWorkspaceModal';
import { readScoped, writeScoped } from '../../../utils/storage';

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

vi.mock('../CreateWorkspaceModal', () => ({
  default: ({ onClose, onCreated }) => (
    <div data-testid="create-workspace-modal">
      <button type="button" onClick={() => onCreated({ id: 'ws-new', name: 'Gamma', slug: 'gamma', starred: false })}>
        Confirm Create
      </button>
      <button type="button" onClick={onClose}>
        Cancel Create
      </button>
    </div>
  ),
}));

const WORKSPACES = [
  { id: 'ws-1', name: 'Alpha Team', slug: 'alpha-team', starred: true },
  { id: 'ws-2', name: 'Beta Lab', slug: 'beta-lab', starred: false },
  { id: 'ws-3', name: 'Research Org', slug: 'res-org-99', starred: false },
];

const renderModal = (props = {}) => {
  const defaults = {
    workspaces: WORKSPACES,
    activeWorkspace: WORKSPACES[0],
    onClose: vi.fn(),
    onSwitch: vi.fn(),
    onCreated: vi.fn(),
    onWorkspaceUpdated: vi.fn(),
  };
  const merged = { ...defaults, ...props };
  return { ...render(<SelectWorkspaceModal {...merged} />), props: merged };
};

const switchButton = (ws) => screen.getByRole('button', { name: `${ws.name} ${ws.slug} · ${ws.id}` });
const querySwitchButton = (ws) => screen.queryByRole('button', { name: `${ws.name} ${ws.slug} · ${ws.id}` });

describe('SelectWorkspaceModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it('renders header controls, search input, tabs, and non-nested workspace and star buttons', () => {
    renderModal();

    expect(screen.getByText('Select a workspace')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Search workspaces...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New Workspace' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Recent' })).toHaveClass('active');
    expect(screen.getByRole('button', { name: 'Starred' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'All' })).toBeInTheDocument();

    const alphaSwitch = switchButton(WORKSPACES[0]);
    const alphaStar = screen.getByRole('button', { name: 'Unstar Alpha Team' });
    const betaStar = screen.getByRole('button', { name: 'Star Beta Lab' });

    expect(alphaSwitch.contains(alphaStar)).toBe(false);
    expect(alphaStar).toHaveAttribute('aria-pressed', 'true');
    expect(betaStar).toHaveAttribute('aria-pressed', 'false');
    expect(alphaSwitch.closest('.gc-ws-select-row')).toHaveClass('active');
  });

  it('shows empty state when the user has no workspaces', () => {
    renderModal({ workspaces: [], activeWorkspace: null });

    expect(screen.getByText("You don't belong to any workspaces yet.")).toBeInTheDocument();
  });

  it('shows valid non-expired recent workspaces first and ignores entries older than 3 hours', () => {
    const now = Date.now();
    writeScoped('recent-workspaces', 'user-1', [
      { id: 'ws-3', timestamp: now - 5 * 60 * 1000 },
      { id: 'ws-2', timestamp: now - 4 * 60 * 60 * 1000 },
    ]);

    renderModal();

    expect(switchButton(WORKSPACES[2])).toBeInTheDocument();
    expect(querySwitchButton(WORKSPACES[1])).not.toBeInTheDocument();
  });

  it('filters workspaces across tabs and search queries by name, slug, and id', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.click(screen.getByRole('button', { name: 'Starred' }));
    expect(switchButton(WORKSPACES[0])).toBeInTheDocument();
    expect(querySwitchButton(WORKSPACES[1])).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'All' }));
    const searchInput = screen.getByPlaceholderText('Search workspaces...');

    await user.type(searchInput, '  RES-ORG-99  ');
    expect(switchButton(WORKSPACES[2])).toBeInTheDocument();
    expect(querySwitchButton(WORKSPACES[0])).not.toBeInTheDocument();

    await user.clear(searchInput);
    await user.type(searchInput, 'ws-2');
    expect(switchButton(WORKSPACES[1])).toBeInTheDocument();

    await user.clear(searchInput);
    await user.type(searchInput, 'nonexistent');
    expect(screen.getByText('No workspaces match your search.')).toBeInTheDocument();
  });

  it('shows empty starred message when switching to Starred with no starred workspaces', async () => {
    const user = userEvent.setup();
    renderModal({
      workspaces: [{ id: 'ws-2', name: 'Beta Lab', slug: 'beta-lab', starred: false }],
      activeWorkspace: null,
    });

    await user.click(screen.getByRole('button', { name: 'Starred' }));
    expect(
      screen.getByText('No starred workspaces yet — click the star on a workspace to pin it here.')
    ).toBeInTheDocument();
  });

  it('switches workspace, persists recent selection, and closes the modal', async () => {
    const user = userEvent.setup();
    const { props } = renderModal();

    await user.click(switchButton(WORKSPACES[1]));

    expect(props.onSwitch).toHaveBeenCalledWith(WORKSPACES[1]);
    expect(props.onClose).toHaveBeenCalledTimes(1);
    const stored = readScoped('recent-workspaces', 'user-1', []);
    expect(stored[0].id).toBe('ws-2');
  });

  it('closes when clicking the accessible Close button', async () => {
    const user = userEvent.setup();
    const { props } = renderModal();

    await user.click(screen.getByRole('button', { name: 'Close' }));

    expect(props.onClose).toHaveBeenCalledTimes(1);
  });

  it('opens CreateWorkspaceModal and forwards onCreated before closing', async () => {
    const user = userEvent.setup();
    const { props } = renderModal();

    await user.click(screen.getByRole('button', { name: 'New Workspace' }));
    expect(screen.getByTestId('create-workspace-modal')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Confirm Create' }));
    expect(props.onCreated).toHaveBeenCalledWith({
      id: 'ws-new',
      name: 'Gamma',
      slug: 'gamma',
      starred: false,
    });
    expect(props.onClose).toHaveBeenCalledTimes(1);
  });

  it('toggles star via click and keyboard without switching workspace, and guards in-flight requests', async () => {
    const user = userEvent.setup();
    let resolvePatch;
    mocks.api.patch.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolvePatch = resolve;
        })
    );
    const updatedBeta = { ...WORKSPACES[1], starred: true };
    const { props } = renderModal();

    const betaStar = screen.getByRole('button', { name: 'Star Beta Lab' });
    await user.click(betaStar);
    expect(betaStar).toBeDisabled();
    await user.click(betaStar);

    expect(mocks.api.patch).toHaveBeenCalledTimes(1);
    expect(mocks.api.patch).toHaveBeenCalledWith('/workspaces/ws-2/star', { starred: true });

    resolvePatch({ data: updatedBeta });
    await waitFor(() => expect(props.onWorkspaceUpdated).toHaveBeenCalledWith(updatedBeta));
    expect(mocks.invalidate).toHaveBeenCalledWith('/workspaces');
    expect(props.onSwitch).not.toHaveBeenCalled();
    expect(props.onClose).not.toHaveBeenCalled();

    const updatedAlpha = { ...WORKSPACES[0], starred: false };
    mocks.api.patch.mockResolvedValueOnce({ data: updatedAlpha });
    const alphaStar = screen.getByRole('button', { name: 'Unstar Alpha Team' });
    alphaStar.focus();
    await user.keyboard('{Enter}');

    await waitFor(() => expect(mocks.api.patch).toHaveBeenCalledWith('/workspaces/ws-1/star', { starred: false }));
    expect(props.onWorkspaceUpdated).toHaveBeenCalledWith(updatedAlpha);
    expect(props.onSwitch).not.toHaveBeenCalled();
  });

  it('surfaces star toggle API errors via toast without calling onWorkspaceUpdated', async () => {
    const user = userEvent.setup();
    mocks.api.patch.mockRejectedValueOnce({ response: { data: { detail: 'Permission denied' } } });
    const { props } = renderModal();

    await user.click(screen.getByRole('button', { name: 'Star Beta Lab' }));

    await waitFor(() => expect(mocks.toast.error).toHaveBeenCalledWith('Permission denied'));
    expect(props.onWorkspaceUpdated).not.toHaveBeenCalled();
    expect(mocks.invalidate).not.toHaveBeenCalled();

    mocks.api.patch.mockRejectedValueOnce({});
    await user.click(screen.getByRole('button', { name: 'Unstar Alpha Team' }));

    await waitFor(() =>
      expect(mocks.toast.error).toHaveBeenCalledWith('Failed to update starred workspace.')
    );
  });
});
