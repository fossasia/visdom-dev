/* Copyright 2017-present, The Visdom Authors */
import { useMemo, useState } from 'react';
import { Building2, Check, Plus, Search, Star, X } from 'lucide-react';
import { api, useAuth } from '../../context/AuthContext';
import { readScoped, writeScoped } from '../../utils/storage';
import { invalidate } from '../../utils/requestCache';
import { parseApiError } from '../../utils/helpers';
import { useToast } from '../toast/useToast';
import ModalPortal from '../ModalPortal';
import CreateWorkspaceModal from './CreateWorkspaceModal';

const RECENT_KEY = 'recent-workspaces';
const MAX_RECENT = 8;
const THREE_HOURS_MS = 3 * 60 * 60 * 1000;

const getRecentIds = (userId) => {
  const items = readScoped(RECENT_KEY, userId, []);
  if (!Array.isArray(items)) return [];
  const now = Date.now();
  return items.filter((item) => now - item.timestamp <= THREE_HOURS_MS).map((item) => item.id);
};

const pushRecentId = (userId, id) => {
  const items = readScoped(RECENT_KEY, userId, []);
  const list = Array.isArray(items) ? items : [];
  const now = Date.now();
  const filtered = list.filter((item) => item.id !== id && now - item.timestamp <= THREE_HOURS_MS);
  writeScoped(RECENT_KEY, userId, [{ id, timestamp: now }, ...filtered].slice(0, MAX_RECENT));
};

const SECTIONS = [
  { id: 'recent', label: 'Recent' },
  { id: 'starred', label: 'Starred' },
  { id: 'all', label: 'All' },
];

const SelectWorkspaceModal = ({ workspaces, activeWorkspace, onClose, onSwitch, onCreated, onWorkspaceUpdated }) => {
  const [query, setQuery] = useState('');
  const [section, setSection] = useState('recent');
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [starringIds, setStarringIds] = useState({});
  const { user } = useAuth();
  const toast = useToast();
  const [recentIds] = useState(() => getRecentIds(user?.id));

  const sectioned = useMemo(() => {
    if (section === 'starred') return workspaces.filter((ws) => ws.starred);
    if (section === 'recent') {
      const recent = recentIds.map((id) => workspaces.find((ws) => ws.id === id)).filter(Boolean);
      return recent.length > 0 ? recent : workspaces;
    }
    return workspaces;
  }, [workspaces, section, recentIds]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sectioned;
    return sectioned.filter(
      (ws) => ws.name.toLowerCase().includes(q) || ws.slug.toLowerCase().includes(q) || ws.id.toLowerCase().includes(q)
    );
  }, [sectioned, query]);

  const handleSwitch = (workspace) => {
    pushRecentId(user?.id, workspace.id);
    onSwitch(workspace);
    onClose();
  };

  const handleToggleStar = async (workspace) => {
    if (starringIds[workspace.id]) return;
    setStarringIds((prev) => ({ ...prev, [workspace.id]: true }));
    try {
      const response = await api.patch(`/workspaces/${workspace.id}/star`, { starred: !workspace.starred });
      invalidate('/workspaces');
      onWorkspaceUpdated(response.data);
    } catch (err) {
      toast.error(parseApiError(err, 'Failed to update starred workspace.'));
    } finally {
      setStarringIds((prev) => {
        const next = { ...prev };
        delete next[workspace.id];
        return next;
      });
    }
  };

  const handleCreated = (workspace) => {
    setShowCreateModal(false);
    onCreated(workspace);
    onClose();
  };

  return (
    <ModalPortal onClose={onClose} wide>
      <div className="gc-modal-header">
        <span className="gc-modal-title">Select a workspace</span>
        <div className="gc-flex-row-center">
          <button type="button" className="gc-btn gc-btn-primary" onClick={() => setShowCreateModal(true)}>
            <Plus size={14} />
            New Workspace
          </button>
          <button className="gc-modal-close" onClick={onClose} type="button" aria-label="Close">
            <X size={16} />
          </button>
        </div>
      </div>

      <div className="gc-mb-lg relative">
        <Search
          size={14}
          className="gc-absolute-search-icon"
        />
        <input
          type="text"
          autoFocus
          className="gc-input gc-input-pl-search"
          placeholder="Search workspaces..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      <div className="gc-tabs-header-border">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            type="button"
            onClick={() => setSection(s.id)}
            className={`gc-tab-link-select ${section === s.id ? 'active' : ''}`}
          >
            {s.label}
          </button>
        ))}
      </div>

      <div className="gc-ws-select-list">
        {filtered.length === 0 ? (
          <div className="gc-empty gc-border-none">
            {workspaces.length === 0
              ? "You don't belong to any workspaces yet."
              : section === 'starred'
              ? 'No starred workspaces yet — click the star on a workspace to pin it here.'
              : 'No workspaces match your search.'}
          </div>
        ) : (
          filtered.map((ws) => {
            const isActive = activeWorkspace?.id === ws.id;
            return (
              <div
                key={ws.id}
                className={`gc-ws-select-row gc-ws-select-item ${isActive ? 'active' : ''}`}
              >
                <button
                  type="button"
                  onClick={() => handleSwitch(ws)}
                  className="gc-ws-select-main gc-flex-row-gap-sm-min-w"
                >
                  <Building2 size={14} className="gc-shrink-0" aria-hidden="true" />
                  <span className="gc-min-w-0">
                    <span className="gc-ws-item-name gc-truncate gc-block">
                      {ws.name}
                    </span>
                    {' '}
                    <span className="gc-ws-item-slug gc-truncate gc-block">
                      {ws.slug} <span className="gc-font-mono">· {ws.id}</span>
                    </span>
                  </span>
                </button>

                <div className="gc-ws-select-actions">
                  <button
                    type="button"
                    onClick={() => handleToggleStar(ws)}
                    disabled={Boolean(starringIds[ws.id])}
                    aria-label={ws.starred ? `Unstar ${ws.name}` : `Star ${ws.name}`}
                    aria-pressed={Boolean(ws.starred)}
                    title={ws.starred ? 'Unstar workspace' : 'Star workspace'}
                    className={`gc-ws-select-star ${ws.starred ? 'gc-text-star-active' : 'gc-text-star-inactive'}`}
                  >
                    <Star size={15} fill={ws.starred ? '#f59e0b' : 'none'} aria-hidden="true" />
                  </button>
                  {isActive && <Check size={15} className="gc-text-blue" aria-hidden="true" />}
                </div>
              </div>
            );
          })
        )}
      </div>

      {showCreateModal && (
        <CreateWorkspaceModal onClose={() => setShowCreateModal(false)} onCreated={handleCreated} />
      )}
    </ModalPortal>
  );
};

export default SelectWorkspaceModal;
