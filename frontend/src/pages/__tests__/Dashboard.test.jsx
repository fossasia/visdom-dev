/* Copyright 2017-present, The Visdom Authors */

import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../../App';
import { clearRequestCache } from '../../utils/requestCache';
import { clearAppStorage, writeScoped } from '../../utils/storage';

const mocks = vi.hoisted(() => ({
  apiGet: vi.fn(),
  logout: vi.fn(),
  created: vi.fn(),
  checkout: vi.fn(),
  user: { id: 'user-1', email: 'dev@example.com', username: 'devuser' },
}));

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ user: mocks.user, logout: mocks.logout }),
  api: { get: mocks.apiGet },
}));

vi.mock('../../components/workspace/WorkspaceSwitcher', () => ({
  default: ({ workspaces, activeWorkspace, onSwitch, onCreated, onWorkspaceUpdated }) => (
    <div data-testid="workspace-switcher">
      <span>{activeWorkspace ? activeWorkspace.name : 'Select workspace'}</span>
      {workspaces.map((ws) => (
        <button key={ws.id} onClick={() => onSwitch(ws)} type="button">
          Switch to {ws.name}
        </button>
      ))}
      <button
        onClick={() => onCreated({ id: 'ws-new', name: 'New Lab', slug: 'new-lab', role: 'admin', is_active: true })}
        type="button"
      >
        Mock Create Workspace
      </button>
      <button onClick={() => mocks.created(onCreated)} type="button">
        Start delayed creation
      </button>
      {activeWorkspace && (
        <button
          onClick={() => onWorkspaceUpdated({ ...activeWorkspace, name: `${activeWorkspace.name} Renamed` })}
          type="button"
        >
          Mock Rename Active
        </button>
      )}
    </div>
  ),
}));

vi.mock('../../components/workspace/WorkspaceSettingsTab', () => ({
  default: ({ workspace, onDeleted }) => (
    <div data-testid="settings-tab">
      <span>Settings: {workspace.name}</span>
      <button onClick={() => onDeleted(workspace.id)} type="button">
        Mock Delete Active
      </button>
    </div>
  ),
}));

vi.mock('../../components/workspace/MembersTab', () => ({
  default: ({ workspaceId }) => <div data-testid="members-tab">Members: {workspaceId}</div>,
}));

vi.mock('../../components/workspace/SharedLinksTab', () => ({
  default: ({ workspaceId }) => <div data-testid="shared-tab">Shared: {workspaceId}</div>,
}));

vi.mock('../../components/workspace/KeysTab', () => ({
  default: ({ workspaces }) => <div data-testid="keys-tab">Keys: {workspaces.length}</div>,
}));

vi.mock('../../components/workspace/UsageTab', () => ({
  default: () => <div data-testid="usage-tab">Usage</div>,
}));

vi.mock('../../components/workspace/BillingTab', () => ({
  default: ({ checkout }) => {
    if (checkout) mocks.checkout(checkout);
    return <div data-testid="billing-tab">Billing</div>;
  },
}));

vi.mock('../../components/workspace/PendingInvitesBanner', () => ({
  default: ({ invites, onAccepted, onDeclined }) =>
    invites.length > 0 ? (
      <div data-testid="invites-banner">
        {invites.map((inv) => (
          <div key={inv.workspace.id}>
            <span>Invite: {inv.workspace.name}</span>
            <button onClick={() => onAccepted(inv.workspace.id)} type="button">
              Mock Accept {inv.workspace.id}
            </button>
            <button onClick={() => onDeclined(inv.workspace.id)} type="button">
              Mock Decline {inv.workspace.id}
            </button>
          </div>
        ))}
      </div>
    ) : null,
}));

vi.mock('../../components/workspace/SuspendedBanner', () => ({
  default: ({ workspace }) =>
    workspace && workspace.is_active === false ? <div data-testid="suspended-banner">Suspended</div> : null,
}));

vi.mock('../../components/workspace/RetentionBanner', () => ({
  default: ({ workspace, notice }) =>
    workspace && notice ? <div data-testid="retention-banner">Retention notice</div> : null,
}));

vi.mock('../../components/ProfileModal', () => ({
  default: ({ onClose }) => (
    <div data-testid="profile-modal">
      <button onClick={onClose} type="button">
        Close Profile
      </button>
    </div>
  ),
}));

const WORKSPACE_A = { id: 'ws-1', name: 'Alpha', slug: 'alpha', role: 'admin', is_active: true };
const WORKSPACE_B = { id: 'ws-2', name: 'Beta', slug: 'beta', role: 'member', is_active: true };

const mockEndpoints = ({ workspaces = [], invites = [], retention = null } = {}) => {
  mocks.apiGet.mockImplementation((url) => {
    if (url === '/workspaces') return Promise.resolve({ data: workspaces });
    if (url === '/workspaces/invites/pending') return Promise.resolve({ data: invites });
    if (url.endsWith('/retention')) return Promise.resolve({ data: retention });
    return Promise.reject(new Error(`Unexpected URL: ${url}`));
  });
};

const query = () => new URLSearchParams(window.location.search);

describe('Dashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearRequestCache();
    clearAppStorage();
    mocks.user = { id: 'user-1', email: 'dev@example.com', username: 'devuser' };
    window.history.replaceState(null, '', '/');
  });

  it('shows a loading state before settling on empty-account copy referencing Select workspace', async () => {
    let resolveWorkspaces;
    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') {
        return new Promise((resolve) => {
          resolveWorkspaces = resolve;
        });
      }
      if (url === '/workspaces/invites/pending') return Promise.resolve({ data: [] });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);

    expect(screen.getByText('Loading workspaces...')).toBeInTheDocument();
    expect(screen.queryByText(/You don't have a workspace yet/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId('workspace-switcher')).not.toBeInTheDocument();

    resolveWorkspaces({ data: [] });

    expect(
      await screen.findByText('You don\'t have a workspace yet. Use "Select workspace" in the sidebar to create your first one.')
    ).toBeInTheDocument();
    expect(screen.getByTestId('workspace-switcher')).toBeInTheDocument();
  });

  it('surfaces workspace fetch errors with Retry instead of showing the empty-account message', async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/dashboard?ws=beta');
    let fail = true;
    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') {
        if (fail) {
          return Promise.reject({ response: { data: { detail: 'Database temporarily unavailable.' } } });
        }
        return Promise.resolve({ data: [WORKSPACE_A, WORKSPACE_B] });
      }
      if (url === '/workspaces/invites/pending') return Promise.resolve({ data: [] });
      if (url.endsWith('/retention')) return Promise.resolve({ data: null });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Database temporarily unavailable.');
    expect(screen.queryByText(/You don't have a workspace yet/i)).not.toBeInTheDocument();

    expect(query().get('ws')).toBe('beta');
    fail = false;
    await user.click(screen.getByRole('button', { name: 'Retry' }));

    expect(await screen.findByTestId('settings-tab')).toHaveTextContent('Settings: Beta');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('activates the requested workspace query parameter and disables visualizations for suspended ones', async () => {
    const user = userEvent.setup();
    const suspended = { ...WORKSPACE_A, is_active: false };
    window.history.replaceState(null, '', '/?workspace=beta');
    mockEndpoints({ workspaces: [suspended, WORKSPACE_B] });

    render(<App />);

    expect(await screen.findByTestId('settings-tab')).toHaveTextContent('Settings: Beta');
    expect(document.title).toBe('Beta · Visdom');
    await waitFor(() => expect(query().get('ws')).toBe('beta'));
    expect(query().has('workspace')).toBe(false);

    const vizLink = screen.getByRole('link', { name: 'Visualizations' });
    expect(vizLink).toHaveAttribute('href', '/vis/w/beta/');
    expect(vizLink).toHaveAttribute('aria-disabled', 'false');

    await user.click(screen.getByRole('button', { name: 'Switch to Alpha' }));

    expect(screen.getByTestId('suspended-banner')).toBeInTheDocument();
    const disabledViz = screen.getByText('Visualizations').closest('a');
    expect(disabledViz).not.toHaveAttribute('href');
    expect(disabledViz).toHaveAttribute('aria-disabled', 'true');
  });

  it('keeps ?tab= in the URL, and displays retention notices off the settings tab', async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/?tab=keys');
    mockEndpoints({
      workspaces: [WORKSPACE_A],
      retention: { expiring: ['main'] },
    });

    render(<App />);

    expect(await screen.findByTestId('keys-tab')).toHaveTextContent('Keys: 1');
    expect(query().get('tab')).toBe('keys');
    expect(await screen.findByTestId('retention-banner')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Members' }));
    expect(screen.getByTestId('members-tab')).toHaveTextContent('Members: ws-1');
    expect(query().get('tab')).toBe('members');

    await user.click(screen.getByRole('button', { name: 'Usage' }));
    expect(screen.getByTestId('usage-tab')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Billing' }));
    expect(screen.getByTestId('billing-tab')).toBeInTheDocument();
    expect(query().get('tab')).toBe('billing');
  });

  it('defaults to settings on a bare URL even with a previously stored tab', async () => {
    writeScoped('dashboard-active-tab', 'user-1', 'billing');
    mockEndpoints({ workspaces: [WORKSPACE_A] });
    render(<App />);
    await waitFor(() => expect(query().get('tab')).toBe('workspaces'));
    expect(screen.getByTestId('settings-tab')).toHaveTextContent('Alpha');
  });

  it('consumes checkout once and keeps Billing in history', async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/?tab=billing&checkout=demo&source=mail#plans');
    mockEndpoints({ workspaces: [WORKSPACE_A] });
    render(<App />);
    await waitFor(() => expect(query().get('ws')).toBe('alpha'));
    expect(mocks.checkout).toHaveBeenCalledWith('demo');
    expect(query().has('checkout')).toBe(false);
    expect(query().get('tab')).toBe('billing');
    mocks.checkout.mockClear();
    await user.click(screen.getByRole('button', { name: 'Usage' }));
    expect(query().has('checkout')).toBe(false);
    window.history.back();
    await screen.findByTestId('billing-tab');
    expect(mocks.checkout).not.toHaveBeenCalled();
    expect(query().get('source')).toBe('mail');
    expect(window.location.hash).toBe('#plans');
  });

  it('uses the current history entry when a delayed creation completes', async () => {
    window.history.replaceState(null, '', '/?source=new&tab=usage#new');
    window.history.pushState(null, '', '/?source=old&tab=keys#old');
    mockEndpoints({ workspaces: [WORKSPACE_A] });
    render(<App />);
    await screen.findByText('Alpha');
    await userEvent.click(screen.getByRole('button', { name: 'Start delayed creation' }));
    const complete = mocks.created.mock.lastCall[0];
    window.history.back();
    await screen.findByTestId('usage-tab');
    act(() => complete(WORKSPACE_B));
    await waitFor(() => expect(query().get('ws')).toBe('beta'));
    expect(query().get('source')).toBe('new');
    expect(window.location.hash).toBe('#new');
  });

  it.each(['members', 'shared'])('isolates %s state when history switches workspaces', async (tab) => {
    window.history.replaceState(null, '', '/?ws=alpha&tab=' + tab);
    window.history.pushState(null, '', '/?ws=beta&tab=' + tab);
    mockEndpoints({ workspaces: [WORKSPACE_A, WORKSPACE_B] });
    render(<App />);
    const previous = await screen.findByTestId(tab + '-tab');
    window.history.back();
    await waitFor(() => expect(screen.getByTestId(tab + '-tab')).toHaveTextContent('ws-1'));
    expect(previous).not.toBeInTheDocument();
  });

  it('restores workspace and tab together on Back and Forward without refetching', async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/dashboard?ws=beta&tab=members&source=mail#details');
    mockEndpoints({ workspaces: [WORKSPACE_A, WORKSPACE_B] });
    render(<App />);

    expect(await screen.findByTestId('members-tab')).toHaveTextContent('Members: ws-2');
    expect(screen.getByRole('button', { name: 'Members' })).toHaveAttribute('aria-current', 'page');
    await user.click(screen.getByRole('button', { name: 'Switch to Alpha' }));
    expect(query().get('ws')).toBe('alpha');
    await user.click(screen.getByRole('button', { name: 'Shared Links' }));
    expect(query().get('tab')).toBe('shared');
    expect(query().get('source')).toBe('mail');
    expect(window.location.hash).toBe('#details');
    expect(window.location.pathname).toBe('/dashboard');

    window.history.back();
    expect(await screen.findByTestId('members-tab')).toHaveTextContent('Members: ws-1');
    window.history.back();
    await waitFor(() => expect(screen.getByTestId('members-tab')).toHaveTextContent('Members: ws-2'));
    window.history.forward();
    await waitFor(() => expect(screen.getByTestId('members-tab')).toHaveTextContent('Members: ws-1'));
    window.history.forward();
    expect(await screen.findByTestId('shared-tab')).toHaveTextContent('Shared: ws-1');
    expect(mocks.apiGet.mock.calls.filter(([url]) => url === '/workspaces')).toHaveLength(1);
  });

  it('keeps the current workspace when Back reaches a stale link and preserves Forward', async () => {
    window.history.replaceState(null, '', '/dashboard?ws=gone&tab=members');
    window.history.pushState(null, '', '/dashboard?ws=beta&tab=keys');
    mockEndpoints({ workspaces: [WORKSPACE_A, WORKSPACE_B] });
    render(<App />);
    await screen.findByText('Beta');

    window.history.back();
    expect(await screen.findByTestId('members-tab')).toHaveTextContent('Members: ws-2');
    await waitFor(() => expect(query().get('ws')).toBe('beta'));
    window.history.forward();
    expect(await screen.findByTestId('keys-tab')).toHaveTextContent('Keys: 2');
  });

  it('restores a bookmarked view after remounting without stored preferences', async () => {
    const user = userEvent.setup();
    mockEndpoints({ workspaces: [WORKSPACE_A, WORKSPACE_B] });
    const view = render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Switch to Beta' }));
    await user.click(screen.getByRole('button', { name: 'Members' }));
    view.unmount();
    clearAppStorage();
    render(<App />);
    expect(await screen.findByTestId('members-tab')).toHaveTextContent('Members: ws-2');
  });

  it('corrects unknown values without adding history entries or duplicating the current tab', async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/?ws=gone&tab=unknown');
    const length = window.history.length;
    mockEndpoints({ workspaces: [WORKSPACE_A] });
    render(<App />);

    expect(await screen.findByTestId('settings-tab')).toHaveTextContent('Settings: Alpha');
    await waitFor(() => expect(query().get('ws')).toBe('alpha'));
    expect(query().get('tab')).toBe('workspaces');
    await user.click(screen.getByRole('button', { name: 'Workspaces' }));
    expect(window.history.length).toBe(length);
  });

  it('replaces a stale workspace slug when a refresh removes the active workspace', async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/dashboard?ws=beta&tab=members');
    mockEndpoints({ workspaces: [WORKSPACE_B], invites: [{ workspace: WORKSPACE_A }] });
    render(<App />);
    expect(await screen.findByTestId('members-tab')).toHaveTextContent('Members: ws-2');

    mockEndpoints({ workspaces: [WORKSPACE_A] });
    await user.click(screen.getByRole('button', { name: 'Mock Accept ws-1' }));
    await waitFor(() => expect(query().get('ws')).toBe('alpha'));
    expect(screen.getByTestId('members-tab')).toHaveTextContent('Members: ws-1');
  });

  it('reloads workspaces when a pending invite is accepted and removes declined invites', async () => {
    const user = userEvent.setup();
    let workspacesList = [];
    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') return Promise.resolve({ data: workspacesList });
      if (url === '/workspaces/invites/pending') {
        return Promise.resolve({
          data: [
            { workspace: WORKSPACE_A, role: 'member' },
            { workspace: WORKSPACE_B, role: 'viewer' },
          ],
        });
      }
      if (url.endsWith('/retention')) return Promise.resolve({ data: null });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);

    expect(await screen.findByTestId('invites-banner')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Mock Decline ws-2' }));
    expect(screen.queryByText('Invite: Beta')).not.toBeInTheDocument();

    workspacesList = [WORKSPACE_A];
    await user.click(screen.getByRole('button', { name: 'Mock Accept ws-1' }));

    await waitFor(() => {
      expect(screen.queryByTestId('invites-banner')).not.toBeInTheDocument();
      expect(screen.getByTestId('settings-tab')).toHaveTextContent('Settings: Alpha');
    });
  });

  it('supports creating, renaming, deleting workspaces, opening ProfileModal, and logging out', async () => {
    const user = userEvent.setup();
    mockEndpoints({ workspaces: [WORKSPACE_A] });

    render(<App />);

    expect(await screen.findByTestId('settings-tab')).toHaveTextContent('Settings: Alpha');

    await user.click(screen.getByRole('button', { name: 'Mock Rename Active' }));
    expect(screen.getByTestId('settings-tab')).toHaveTextContent('Settings: Alpha Renamed');

    await user.click(screen.getByRole('button', { name: 'Mock Create Workspace' }));
    expect(screen.getByTestId('settings-tab')).toHaveTextContent('Settings: New Lab');

    await user.click(screen.getByRole('button', { name: 'Mock Delete Active' }));
    expect(query().has('ws')).toBe(false);
    expect(screen.getByText('Select a workspace from the sidebar to get started.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /devuser/i }));
    expect(screen.getByTestId('profile-modal')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Close Profile' }));
    expect(screen.queryByTestId('profile-modal')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Logout/i }));
    expect(mocks.logout).toHaveBeenCalledTimes(1);
  });

  it('uses a finite timeout and falls back when error detail is an empty string', async () => {
    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') {
        return Promise.reject({ response: { data: { detail: '' } } });
      }
      if (url === '/workspaces/invites/pending') return Promise.resolve({ data: [] });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Failed to load workspaces.');
    expect(screen.queryByText(/You don't have a workspace yet/i)).not.toBeInTheDocument();
    expect(mocks.apiGet).toHaveBeenCalledWith('/workspaces', { timeout: 10000 });
  });

  it('ignores stale workspace errors and snapshots after a newer refresh succeeds', async () => {
    const user = userEvent.setup();
    let rejectFirst;
    let resolveSecond;
    let firstDone = false;

    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') {
        if (!firstDone) {
          firstDone = true;
          return new Promise((_, reject) => {
            rejectFirst = reject;
          });
        }
        return new Promise((resolve) => {
          resolveSecond = resolve;
        });
      }
      if (url === '/workspaces/invites/pending') {
        return Promise.resolve({ data: [{ workspace: WORKSPACE_A, role: 'member' }] });
      }
      if (url.endsWith('/retention')) return Promise.resolve({ data: null });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);
    expect(await screen.findByTestId('invites-banner')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Mock Accept ws-1' }));
    await act(async () => {
      resolveSecond({ data: [WORKSPACE_A, WORKSPACE_B] });
    });

    expect(await screen.findByTestId('settings-tab')).toHaveTextContent('Settings: Alpha');
    expect(screen.getByRole('button', { name: 'Switch to Beta' })).toBeInTheDocument();

    await act(async () => {
      rejectFirst({ response: { data: { detail: 'Initial fetch timed out.' } } });
    });

    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Switch to Beta' })).toBeInTheDocument();
  });

  it('ignores stale workspace success responses when a newer refresh has already resolved', async () => {
    const user = userEvent.setup();
    let resolveFirst;
    let resolveSecond;
    let firstDone = false;

    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') {
        if (!firstDone) {
          firstDone = true;
          return new Promise((resolve) => {
            resolveFirst = resolve;
          });
        }
        return new Promise((resolve) => {
          resolveSecond = resolve;
        });
      }
      if (url === '/workspaces/invites/pending') {
        return Promise.resolve({ data: [{ workspace: WORKSPACE_A, role: 'member' }] });
      }
      if (url.endsWith('/retention')) return Promise.resolve({ data: null });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    const view = render(<App />);
    expect(await screen.findByTestId('invites-banner')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Mock Accept ws-1' }));
    await act(async () => {
      resolveSecond({ data: [WORKSPACE_A, WORKSPACE_B] });
    });

    expect(await screen.findByRole('button', { name: 'Switch to Beta' })).toBeInTheDocument();

    await act(async () => {
      resolveFirst({ data: [WORKSPACE_A] });
    });

    expect(screen.getByRole('button', { name: 'Switch to Beta' })).toBeInTheDocument();

    view.unmount();
    window.history.replaceState(null, '', '/?ws=beta&tab=members');
    mockEndpoints({ workspaces: [WORKSPACE_A, WORKSPACE_B] });
    render(<App />);
    expect(await screen.findByTestId('members-tab')).toHaveTextContent('Members: ws-2');
  });

  it('refreshes workspaces on create when initial load failed and keeps alert until refresh succeeds', async () => {
    const user = userEvent.setup();
    let resolveRefresh;
    let calls = 0;

    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') {
        calls += 1;
        if (calls === 1) {
          return Promise.reject({ response: { data: { detail: 'Initial outage' } } });
        }
        return new Promise((resolve) => {
          resolveRefresh = resolve;
        });
      }
      if (url === '/workspaces/invites/pending') return Promise.resolve({ data: [] });
      if (url.endsWith('/retention')) return Promise.resolve({ data: null });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Initial outage');

    await user.click(screen.getByRole('button', { name: 'Mock Create Workspace' }));

    expect(screen.getByTestId('settings-tab')).toHaveTextContent('Settings: New Lab');
    expect(screen.getByRole('alert')).toHaveTextContent('Initial outage');

    await act(async () => {
      resolveRefresh({
        data: [
          WORKSPACE_A,
          { id: 'ws-new', name: 'New Lab', slug: 'new-lab', role: 'admin', is_active: true },
        ],
      });
    });

    await waitFor(() => {
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: 'Switch to Alpha' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Switch to New Lab' })).toBeInTheDocument();
  });

  it('invalidates in-flight workspace snapshots when a workspace is deleted before refresh resolves', async () => {
    const user = userEvent.setup();
    let resolvePreDeleteRefresh;
    let resolvePostDeleteRefresh;
    let calls = 0;

    mocks.apiGet.mockImplementation((url) => {
      if (url === '/workspaces') {
        calls += 1;
        if (calls === 1) {
          return Promise.reject({ response: { data: { detail: 'Initial outage' } } });
        }
        if (calls === 2) {
          return new Promise((resolve) => {
            resolvePreDeleteRefresh = resolve;
          });
        }
        return new Promise((resolve) => {
          resolvePostDeleteRefresh = resolve;
        });
      }
      if (url === '/workspaces/invites/pending') return Promise.resolve({ data: [] });
      if (url.endsWith('/retention')) return Promise.resolve({ data: null });
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Initial outage');

    await user.click(screen.getByRole('button', { name: 'Mock Create Workspace' }));
    expect(screen.getByTestId('settings-tab')).toHaveTextContent('Settings: New Lab');

    await user.click(screen.getByRole('button', { name: 'Mock Delete Active' }));
    expect(screen.queryByTestId('settings-tab')).not.toBeInTheDocument();

    const newLab = { id: 'ws-new', name: 'New Lab', slug: 'new-lab', role: 'admin', is_active: true };
    await act(async () => {
      resolvePreDeleteRefresh({ data: [WORKSPACE_A, newLab] });
    });

    expect(screen.queryByRole('button', { name: 'Switch to New Lab' })).not.toBeInTheDocument();

    await act(async () => {
      resolvePostDeleteRefresh({ data: [WORKSPACE_A] });
    });

    expect(await screen.findByTestId('settings-tab')).toHaveTextContent('Settings: Alpha');
    expect(screen.queryByRole('button', { name: 'Switch to New Lab' })).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
