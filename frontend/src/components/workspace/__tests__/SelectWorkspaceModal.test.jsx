/* Copyright 2017-present, The Visdom Authors */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SelectWorkspaceModal from '../SelectWorkspaceModal';
import { readScoped, writeScoped } from '../../../utils/storage';

const mocks = vi.hoisted(() => ({
  auth: { user: { id: 'user-1' } },
}));

vi.mock('../../../context/AuthContext', () => ({
  useAuth: () => mocks.auth,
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
    starringIds: {},
    onToggleStar: vi.fn(),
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
    expect(betaStar).not.toHaveAttribute('aria-disabled');
    expect(alphaSwitch.closest('.gc-ws-select-row')).toHaveClass('active');
  });

  it('shows empty state when the user has no workspaces', () => {
    renderModal({ workspaces: [], activeWorkspace: null });

    expect(screen.getByText("You don't belong to any workspaces yet.")).toBeInTheDocument();
  });

  it('shows a loading status until the first workspace list arrives', () => {
    const { props, rerender } = renderModal({ workspaces: [], activeWorkspace: null, isLoading: true });

    expect(screen.getByRole('status')).toHaveTextContent('Loading workspaces...');
    expect(screen.queryByText("You don't belong to any workspaces yet.")).not.toBeInTheDocument();

    rerender(<SelectWorkspaceModal {...props} isLoading={false} />);

    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(screen.getByText("You don't belong to any workspaces yet.")).toBeInTheDocument();
  });

  it('keeps the selected section, search query, and matching rows during a refresh', async () => {
    const user = userEvent.setup();
    const { props, rerender } = renderModal();

    await user.click(screen.getByRole('button', { name: 'Starred' }));
    const search = screen.getByPlaceholderText('Search workspaces...');
    await user.type(search, 'Team');
    const alpha = switchButton(WORKSPACES[0]);

    rerender(<SelectWorkspaceModal {...props} isLoading />);

    expect(screen.getByRole('status')).toHaveTextContent('Loading workspaces...');
    expect(alpha).toBeInTheDocument();
    expect(search).toHaveValue('Team');
    expect(screen.getByRole('button', { name: 'Starred' })).toHaveClass('active');

    const newMatch = { id: 'ws-4', name: 'New Team', slug: 'new-team', starred: true };
    const wrongSection = { id: 'ws-5', name: 'Other Team', slug: 'other-team', starred: false };
    const wrongQuery = { id: 'ws-6', name: 'Research Lab', slug: 'research-lab', starred: true };
    rerender(
      <SelectWorkspaceModal
        {...props}
        workspaces={[...WORKSPACES, newMatch, wrongSection, wrongQuery]}
        isLoading={false}
      />
    );

    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(switchButton(newMatch)).toBeInTheDocument();
    expect(querySwitchButton(wrongSection)).not.toBeInTheDocument();
    expect(querySwitchButton(wrongQuery)).not.toBeInTheDocument();
    expect(search).toHaveValue('Team');
    expect(screen.getByRole('button', { name: 'Starred' })).toHaveClass('active');
  });

  it('offers retry inside the picker when the initial workspace fetch fails', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    const { props, rerender } = renderModal({
      workspaces: [], activeWorkspace: null, loadError: 'Workspace service unavailable.', onRetry,
    });

    expect(screen.getByRole('alert')).toHaveTextContent('Workspace service unavailable.');
    expect(screen.queryByText("You don't belong to any workspaces yet.")).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(onRetry).toHaveBeenCalledOnce();

    rerender(<SelectWorkspaceModal {...props} loadError="" isLoading />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading workspaces...');
  });

  it('keeps previously loaded rows visible with an error when refresh fails', () => {
    renderModal({ loadError: 'Workspace service unavailable.', onRetry: vi.fn() });

    expect(screen.getByRole('alert')).toHaveTextContent('Workspace service unavailable.');
    expect(switchButton(WORKSPACES[0])).toBeInTheDocument();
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

  it('forwards star toggles on click, Enter, and Space without switching workspace', async () => {
    const user = userEvent.setup();
    const { props } = renderModal();

    await user.click(screen.getByRole('button', { name: 'Star Beta Lab' }));
    expect(props.onToggleStar).toHaveBeenCalledWith(WORKSPACES[1]);

    const alphaStar = screen.getByRole('button', { name: 'Unstar Alpha Team' });
    alphaStar.focus();
    await user.keyboard('{Enter}');
    expect(props.onToggleStar).toHaveBeenCalledWith(WORKSPACES[0]);

    const researchStar = screen.getByRole('button', { name: 'Star Research Org' });
    researchStar.focus();
    await user.keyboard(' ');
    expect(props.onToggleStar).toHaveBeenCalledWith(WORKSPACES[2]);

    expect(props.onSwitch).not.toHaveBeenCalled();
    expect(props.onClose).not.toHaveBeenCalled();
  });

  it('keeps pending star buttons focusable via aria-disabled and blocks repeat activation', async () => {
    const user = userEvent.setup();
    const { props } = renderModal({ starringIds: { 'ws-2': true } });

    const betaStar = screen.getByRole('button', { name: 'Star Beta Lab' });
    expect(betaStar).not.toBeDisabled();
    expect(betaStar).toHaveAttribute('aria-disabled', 'true');

    betaStar.focus();
    expect(betaStar).toHaveFocus();

    await user.click(betaStar);
    await user.keyboard('{Enter}');
    await user.keyboard(' ');

    expect(props.onToggleStar).not.toHaveBeenCalled();
    expect(betaStar).toHaveFocus();
  });
});
