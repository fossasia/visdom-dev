/* Copyright 2017-present, The Visdom Authors */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useAuth, api } from '../context/AuthContext';
import { Building2, CreditCard, Gauge, Key, LineChart, Link2, LogOut, User, Users } from 'lucide-react';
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
import { cachedGet, invalidate } from '../utils/requestCache';
import { pickActiveWorkspace, requestedWorkspaceSlug, WORKSPACE_QUERY_PARAM } from '../utils/activeWorkspace';
import { parseApiError } from '../utils/helpers';
import usePageTitle from '../hooks/usePageTitle';

const TABS = [
  { id: 'workspaces', label: 'Workspaces', icon: Building2 },
  { id: 'members', label: 'Members', icon: Users },
  { id: 'keys', label: 'Keys & API', icon: Key },
  { id: 'shared', label: 'Shared Links', icon: Link2 },
  { id: 'usage', label: 'Usage', icon: Gauge },
  { id: 'billing', label: 'Billing', icon: CreditCard },
];

const WORKSPACE_SCOPED_TABS = new Set(['workspaces', 'members', 'shared']);
const TAB_IDS = new Set(TABS.map((tab) => tab.id));
const DEFAULT_TAB = 'workspaces';
const WORKSPACES_FETCH_TIMEOUT_MS = 10000;
const WORKSPACES_LOAD_ERROR = 'Failed to load workspaces.';

const Dashboard = () => {
  const { user, logout } = useAuth();
  const [workspaces, setWorkspaces] = useState([]);
  const [fallbackWorkspace, setFallbackWorkspace] = useState(null);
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
  const location = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(location.search);
  const tab = params.get('tab');
  const activeTab = TAB_IDS.has(tab) ? tab : DEFAULT_TAB;
  const requestedSlug = requestedWorkspaceSlug(params);
  const initialSlug = useRef(requestedSlug);
  const checkout = activeTab === 'billing' ? params.get('checkout') : null;
  const requested = workspaces.find((ws) => ws.slug === requestedSlug);
  const activeWorkspace = requested || fallbackWorkspace;

  // Remember the last valid selection for history entries with a stale slug.
  if (requested && requested.id !== fallbackWorkspace?.id) {
    setFallbackWorkspace(requested);
  }

  const showView = useCallback((slug, tabId, replace = false) => {
    const query = new URLSearchParams(location.search);
    query.set('tab', tabId);
    query.delete('checkout');
    if (slug !== undefined) {
      query.delete(WORKSPACE_QUERY_PARAM);
      if (slug) query.set('ws', slug);
      else query.delete('ws');
    }
    const search = '?' + query.toString();
    if (search !== location.search) {
      navigate({ search, hash: location.hash }, { replace, state: location.state });
    }
  }, [location, navigate]);

  // Modal callbacks can finish after Back or Forward changed the current entry.
  const latestView = useRef(showView);
  useLayoutEffect(() => {
    latestView.current = showView;
  }, [showView]);

  // Don't discard a deep link before the workspace list arrives or on a failed load.
  const activeSlug = activeWorkspace?.slug;
  useEffect(() => {
    if (!workspacesLoading && !workspacesError) {
      showView(activeSlug ?? null, activeTab, true);
    } else if (checkout) {
      showView(undefined, activeTab, true);
    }
  }, [activeSlug, activeTab, checkout, showView, workspacesLoading, workspacesError]);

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
      setFallbackWorkspace((prev) => pickActiveWorkspace(prev, data, null) ?? data[0] ?? null);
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
    // Validate a bookmarked slug against fresh data before rewriting the URL.
    fetchWorkspaces(Boolean(initialSlug.current));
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
    latestView.current(workspace.slug, DEFAULT_TAB);
    reconcileWorkspaceMutation();
  };

  const handleWorkspaceUpdated = (workspace) => {
    setWorkspaces((prev) =>
      prev.map((ws) => (ws.id === workspace.id ? workspace : ws))
    );
    setFallbackWorkspace((prev) => (prev?.id === workspace.id ? workspace : prev));
    reconcileWorkspaceMutation();
  };

  const handleWorkspaceRemoved = (workspaceId) => {
    setWorkspaces((prev) => prev.filter((ws) => ws.id !== workspaceId));
    setFallbackWorkspace((prev) => (prev?.id === workspaceId ? null : prev));
    latestView.current(null, DEFAULT_TAB, true);
    reconcileWorkspaceMutation();
  };

  const needsWorkspace = WORKSPACE_SCOPED_TABS.has(activeTab) && !activeWorkspace;
  const canVisualize = Boolean(activeWorkspace) && activeWorkspace.is_active !== false;

  return (
    <div className="gc-shell">
      <aside className="gc-sidebar">
        <a href="/" className="gc-logo" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <img src="/logo.svg" alt="Visdom Logo" style={{ height: '24px', width: '24px', borderRadius: '4px' }} />
          <span>visdom</span>
        </a>

        {!workspacesLoading && (
          <WorkspaceSwitcher
            workspaces={workspaces}
            activeWorkspace={activeWorkspace}
            onSwitch={(workspace) => showView(workspace.slug, activeTab)}
            onCreated={handleWorkspaceCreated}
            onWorkspaceUpdated={handleWorkspaceUpdated}
          />
        )}

        <nav className="gc-sidebar-nav">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                className={`gc-tab ${activeTab === tab.id ? 'active' : ''}`}
                aria-current={activeTab === tab.id ? 'page' : undefined}
                onClick={() => showView(activeSlug, tab.id)}
                type="button"
              >
                <Icon size={15} />
                {tab.label}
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
            <User size={13} />
            <span className="gc-sidebar-user-email">{user?.username || user?.email}</span>
          </button>
          {user?.has_staff_access && <a className="gc-btn" href="/admin/">Switch to admin dashboard</a>}
          <button onClick={logout} className="gc-btn" type="button">
            <LogOut size={13} />
            Logout
          </button>
        </div>
      </aside>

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
            <button className="gc-btn" onClick={() => fetchWorkspaces(true)} type="button">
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
                key={activeWorkspace.id}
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
              <SharedLinksTab key={activeWorkspace.id} workspaceId={activeWorkspace.id} isAdmin={isAdmin} />
            )}

            {activeTab === 'usage' && <UsageTab />}
            {activeTab === 'billing' && <BillingTab checkout={checkout} />}
          </>
        )}
      </main>
    </div>
  );
};

export default Dashboard;
