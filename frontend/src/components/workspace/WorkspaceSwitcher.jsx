/* Copyright 2017-present, The Visdom Authors */
import { useRef, useState } from 'react';
import { Building2, ChevronDown } from 'lucide-react';
import { api } from '../../context/AuthContext';
import { invalidate } from '../../utils/requestCache';
import { parseApiError } from '../../utils/helpers';
import { useToast } from '../toast/useToast';
import SelectWorkspaceModal from './SelectWorkspaceModal';

const WorkspaceSwitcher = ({
  workspaces, activeWorkspace, isLoading, loadError, onRetry, onSwitch, onCreated, onWorkspaceUpdated,
}) => {
  const [showSelect, setShowSelect] = useState(false);
  const [starringIds, setStarringIds] = useState({});
  const pendingStarIdsRef = useRef(new Set());
  const toast = useToast();

  const handleToggleStar = async (workspace) => {
    if (pendingStarIdsRef.current.has(workspace.id)) return;
    pendingStarIdsRef.current.add(workspace.id);
    setStarringIds((prev) => ({ ...prev, [workspace.id]: true }));
    try {
      const response = await api.patch(`/workspaces/${workspace.id}/star`, { starred: !workspace.starred });
      invalidate('/workspaces');
      onWorkspaceUpdated(response.data);
    } catch (err) {
      toast.error(parseApiError(err, 'Failed to update starred workspace.'));
    } finally {
      pendingStarIdsRef.current.delete(workspace.id);
      setStarringIds((prev) => {
        const next = { ...prev };
        delete next[workspace.id];
        return next;
      });
    }
  };

  return (
    <div className="gc-ws-switcher">
      <button className="gc-ws-trigger" onClick={() => setShowSelect(true)} type="button">
        <Building2 size={14} />
        <span className="gc-ws-trigger-label">
          {activeWorkspace ? activeWorkspace.name : 'Select workspace'}
        </span>
        <ChevronDown size={14} className="gc-ml-auto gc-shrink-0" />
      </button>

      {showSelect && (
        <SelectWorkspaceModal
          workspaces={workspaces}
          activeWorkspace={activeWorkspace}
          isLoading={isLoading}
          loadError={loadError}
          onRetry={onRetry}
          onClose={() => setShowSelect(false)}
          onSwitch={onSwitch}
          onCreated={onCreated}
          starringIds={starringIds}
          onToggleStar={handleToggleStar}
        />
      )}
    </div>
  );
};

export default WorkspaceSwitcher;
