/* Copyright 2017-present, The Visdom Authors */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useAuth, api } from '../context/AuthContext';
import { CreditCard, Gauge, Key, Layers, LineChart, Link2, LogOut, Shield, User, Users } from 'lucide-react';
import DashboardSidebar from '../components/DashboardSidebar';
import WorkspaceSwitcher from '../components/workspace/WorkspaceSwitcher';
import WorkspaceSettingsTab from '../components/workspace/WorkspaceSettingsTab';
import MembersTab from '../components/workspace/MembersTab';
import SharedLinksTab from '../components/workspace/SharedLinksTab';
import KeysTab from '../components/workspace/KeysTab';
import BillingTab from '../components/workspace/BillingTab';
import UsageTab from '../components/workspace/UsageTab';
import PendingInvitesBanner from '../components/workspace/PendingInvitesBanner';
import RetentionBanner from '../components/workspace/RetentionBanner';
import SuspendedBanner from '../components/workspace/SuspendedBanner';
import ProfileModal from '../components/ProfileModal';
import { readScoped, writeScoped } from '../utils/storage';
import { cachedGet, invalidate } from '../utils/requestCache';
import { pickActiveWorkspace, requestedWorkspaceSlug } from '../utils/activeWorkspace';
import { parseApiError } from '../utils/helpers';
import usePageTitle from '../hooks/usePageTitle';

const TABS = [
  { id: 'workspaces', label: 'Workspaces', icon: Layers },
  { id: 'members', label: 'Members', icon: Users },
  { id: 'keys', label: 'Keys & API', icon: Key },
  { id: 'shared', label: 'Shared Links', icon: Link2 },
  { id: 'usage', label: 'Usage', icon: Gauge },
  { id: 'billing', label: 'Billing', icon: CreditCard },
];

const WORKSPACE_SCOPED_TABS = new Set(['workspaces', 'members', 'shared']);
const TAB_IDS = new Set(TABS.map((tab) => tab.id));
const ACTIVE_TAB_STORAGE_KEY = 'dashboard-active-tab';
const DEFAULT_TAB = 'workspaces';
const WORKSPACES_FETCH_TIMEOUT_MS = 10000;
const WORKSPACES_LOAD_ERROR = 'Failed to load workspaces.';

const Dashboard = () => {
  const { user, logout } = useAuth();
  const [workspaces, setWorkspaces] = useState([]);
  const [activeWorkspace, setActiveWorkspace] = useState(null);
  const [workspacesLoading, setWorkspacesLoading] = useState(true);
  const [workspacesError, setWorkspacesErrorState] = useState('');
  const [pendingInvites, setPendingInvites] = useState([]);
  const workspaceRequestIdRef = useRef(0);
  const workspacesLoadedRef = useRef(false);
  const workspacesErrorRef = useRef('');
  const workspacesInFlightRef = useRef(false);

  const setWorkspacesError = useCallback((message) => {
    workspacesErrorRef.current = message;
    setWorkspacesErrorState(message);
  }, []);
  const [showProfileModal, setShowProfileModal] = useState(false);
  const [activeTab, setActiveTab] = useState(() => {
    const asked = new URLSearchParams(window.location.search).get('tab');
    if (asked && TAB_IDS.has(asked)) return asked;
    const stored = readScoped(ACTIVE_TAB_STORAGE_KEY, user?.id);
    return stored && TAB_IDS.has(stored) ? stored : DEFAULT_TAB;
  });

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (!params.has('tab')) return;
    params.delete('tab');
    const rest = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${rest ? `?${rest}` : ''}`);
  }, []);

  usePageTitle(activeWorkspace?.name || 'Dashboard');

  const isAdmin = activeWorkspace?.role === 'admin';
  const activeWorkspaceId = activeWorkspace?.id;
  const [retention, setRetention] = useState(null);

  useEffect(() => {
    if (!activeWorkspaceId) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setRetention(null);
      return undefined;
    }
    let live = true;
    const key = `/workspaces/${activeWorkspaceId}/retention`;
    cachedGet(key, () => api.get(key).then((res) => res.data))
      .then((data) => {
        if (live) setRetention(data);
      })
      .catch(() => {
        if (live) setRetention(null);
      });
    return () => {
      live = false;
    };
  }, [activeWorkspaceId]);

  useEffect(() => {
    writeScoped(ACTIVE_TAB_STORAGE_KEY, user?.id, activeTab);
  }, [activeTab, user?.id]);

  const fetchWorkspaces = useCallback(async (force = false, { preserveError = false } = {}) => {
    const reqId = ++workspaceRequestIdRef.current;
    workspacesInFlightRef.current = true;
    setWorkspacesLoading(true);
    if (!preserveError) {
      setWorkspacesError('');
    }
    try {
      const data = await cachedGet(
        '/workspaces',
        () => api.get('/workspaces', { timeout: WORKSPACES_FETCH_TIMEOUT_MS }).then((res) => res.data),
        { force }
      );
      if (reqId !== workspaceRequestIdRef.current) return;
      workspacesLoadedRef.current = true;
      setWorkspaces(data);
      setWorkspacesError('');
      setActiveWorkspace((prev) =>
        pickActiveWorkspace(prev, data, requestedWorkspaceSlug(window.location.search))
      );
    } catch (err) {
      if (reqId !== workspaceRequestIdRef.current) return;
      const message = err ? parseApiError(err, WORKSPACES_LOAD_ERROR) : '';
      setWorkspacesError(message || WORKSPACES_LOAD_ERROR);
    } finally {
      if (reqId === workspaceRequestIdRef.current) {
        workspacesInFlightRef.current = false;
        setWorkspacesLoading(false);
      }
    }
  }, [setWorkspacesError]);

  const fetchPendingInvites = useCallback(async () => {
    const key = '/workspaces/invites/pending';
    try {
      const data = await cachedGet(key, () => api.get(key).then((res) => res.data));
      setPendingInvites(data);
    } catch (err) {
      console.error(err);
    }
  }, []);

  useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect
fetchWorkspaces();
    fetchPendingInvites();
  }, [fetchWorkspaces, fetchPendingInvites]);

  const handleInviteAccepted = (workspaceId) => {
    setPendingInvites((prev) => prev.filter((inv) => inv.workspace.id !== workspaceId));
    invalidate('/workspaces');
    fetchWorkspaces(true);
  };

  const handleInviteDeclined = (workspaceId) => {
    setPendingInvites((prev) => prev.filter((inv) => inv.workspace.id !== workspaceId));
    invalidate('/workspaces/invites/pending');
  };

  const reconcileWorkspaceMutation = () => {
    const wasInFlight = workspacesInFlightRef.current;
    invalidate('/workspaces');
    workspaceRequestIdRef.current += 1;
    workspacesInFlightRef.current = false;
    setWorkspacesLoading(false);
    if (wasInFlight || !workspacesLoadedRef.current || workspacesErrorRef.current) {
      fetchWorkspaces(true, { preserveError: true });
    }
  };

  const handleWorkspaceCreated = (workspace) => {
    setWorkspaces((prev) => (prev.some((ws) => ws.id === workspace.id) ? prev : [...prev, workspace]));
    setActiveWorkspace(workspace);
    setActiveTab(DEFAULT_TAB);
    reconcileWorkspaceMutation();
  };

  const handleWorkspaceUpdated = (workspace) => {
    setWorkspaces((prev) =>
      prev.map((ws) => (ws.id === workspace.id ? workspace : ws))
    );
    setActiveWorkspace((prev) => (prev?.id === workspace.id ? workspace : prev));
    reconcileWorkspaceMutation();
  };

  const handleWorkspaceRemoved = (workspaceId) => {
    setWorkspaces((prev) => prev.filter((ws) => ws.id !== workspaceId));
    setActiveWorkspace((prev) => (prev?.id === workspaceId ? null : prev));
    setActiveTab(DEFAULT_TAB);
    reconcileWorkspaceMutation();
  };

  const needsWorkspace = WORKSPACE_SCOPED_TABS.has(activeTab) && !activeWorkspace;
  const canVisualize = Boolean(activeWorkspace) && activeWorkspace.is_active !== false;
  const retryWorkspaces = () => fetchWorkspaces(true);

  return (
    <div className="gc-shell">
      <DashboardSidebar>

        <WorkspaceSwitcher
          workspaces={workspaces}
          activeWorkspace={activeWorkspace}
          isLoading={workspacesLoading}
          loadError={workspacesError}
          onRetry={retryWorkspaces}
          onSwitch={setActiveWorkspace}
          onCreated={handleWorkspaceCreated}
          onWorkspaceUpdated={handleWorkspaceUpdated}
        />

        <nav className="gc-sidebar-nav">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                className={`gc-tab ${activeTab === tab.id ? 'active' : ''}`}
                onClick={() => setActiveTab(tab.id)}
                type="button"
                aria-current={activeTab === tab.id ? 'page' : undefined}
              >
                <Icon size={15} />
                <span>{tab.label}</span>
              </button>
            );
          })}

          <a
            className="gc-tab gc-tab-viz"
            href={canVisualize ? `/vis/w/${activeWorkspace.slug}/` : undefined}
            aria-disabled={!canVisualize}
            onClick={(e) => {
              if (!canVisualize) e.preventDefault();
            }}
            title={
              canVisualize
                ? `Open ${activeWorkspace.name}'s visualizations`
                : activeWorkspace
                  ? `${activeWorkspace.name} is suspended`
                  : 'Select a workspace to open its visualizations'
            }
          >
            <LineChart size={15} />
            <span>Visualizations</span>
          </a>
        </nav>

        <div className="gc-sidebar-footer">
          <button
            onClick={() => setShowProfileModal(true)}
            className="gc-sidebar-user gc-truncate gc-sidebar-user-btn"
            type="button"
            title="Edit profile"
          >
            <User size={15} />
            <span className="gc-sidebar-user-email">{user?.username || user?.email}</span>
          </button>
          {user?.has_staff_access && (
            <a className="gc-btn" href="/admin/">
              <Shield size={15} aria-hidden="true" />
              <span>Switch to admin dashboard</span>
            </a>
          )}
          <button onClick={logout} className="gc-btn" type="button">
            <LogOut size={15} />
            <span>Logout</span>
          </button>
        </div>
      </DashboardSidebar>

      {showProfileModal && <ProfileModal onClose={() => setShowProfileModal(false)} />}

      <main className="gc-main">
        <PendingInvitesBanner
          invites={pendingInvites}
          currentUserId={user?.id}
          onAccepted={handleInviteAccepted}
          onDeclined={handleInviteDeclined}
        />

        <SuspendedBanner workspace={activeWorkspace} />
        {activeTab !== 'workspaces' && <RetentionBanner workspace={activeWorkspace} notice={retention} />}

        {workspacesError && (
          <div className="gc-form-error gc-flex-row-center" role="alert">
            <span>{workspacesError}</span>
            <button className="gc-btn" onClick={retryWorkspaces} type="button">
              Retry
            </button>
          </div>
        )}

        {needsWorkspace ? (
          workspacesLoading ? (
            <section className="gc-panel">
              <div className="gc-empty">Loading workspaces...</div>
            </section>
          ) : workspacesError ? null : (
            <section className="gc-panel">
              <div className="gc-empty">
                {workspaces.length === 0
                  ? 'You don\'t have a workspace yet. Use "Select workspace" in the sidebar to create your first one.'
                  : 'Select a workspace from the sidebar to get started.'}
              </div>
            </section>
          )
        ) : (
          <>
            {activeTab === 'workspaces' && activeWorkspace && (
              <WorkspaceSettingsTab
                workspace={activeWorkspace}
                isAdmin={isAdmin}
                currentUserId={user?.id}
                retention={retention}
                onDeleted={handleWorkspaceRemoved}
                onLeave={handleWorkspaceRemoved}
              />
            )}

            {activeTab === 'members' && activeWorkspace && (
              <MembersTab
                workspaceId={activeWorkspace.id}
                currentUserId={user?.id}
                isAdmin={isAdmin}
                ownerId={activeWorkspace.created_by}
                onOwnerChanged={handleWorkspaceUpdated}
              />
            )}

            {activeTab === 'keys' && (
              <KeysTab workspaces={workspaces} activeWorkspace={activeWorkspace} />
            )}

            {activeTab === 'shared' && activeWorkspace && (
              <SharedLinksTab workspaceId={activeWorkspace.id} isAdmin={isAdmin} />
            )}

            {activeTab === 'usage' && <UsageTab />}
            {activeTab === 'billing' && <BillingTab />}
          </>
        )}
      </main>
    </div>
  );
};

export default Dashboard;
