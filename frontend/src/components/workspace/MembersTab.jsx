/* Copyright 2017-present, The Visdom Authors */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Crown, UserPlus, Users, X } from 'lucide-react';
import { api } from '../../context/AuthContext';
import { useConfirm } from '../../context/ConfirmContext';
import { useToast } from '../toast/useToast';
import InviteMemberModal from './InviteMemberModal';
import { cachedGet, invalidate } from '../../utils/requestCache';
import { ROLE_BADGE, parseApiError } from '../../utils/helpers';

const isSameMember = (a, b) => {
  if (a.user_id && b.user_id) return a.user_id === b.user_id;
  if (a.invite_id && b.invite_id) return a.invite_id === b.invite_id;
  return a === b;
};

const MembersTab = ({ workspaceId, currentUserId, isAdmin, ownerId, onOwnerChanged }) => {
  const [membersState, setMembersState] = useState({ workspaceId, items: [] });
  const [fetchState, setFetchState] = useState({ workspaceId, loading: true, error: '' });
  const [inviteWorkspaceId, setInviteWorkspaceId] = useState(null);
  const showInvite = inviteWorkspaceId === workspaceId;
  const confirm = useConfirm();
  const toast = useToast();
  const fetchGenerationRef = useRef(0);
  const activeWorkspaceIdRef = useRef(workspaceId);
  const inFlightFetchRef = useRef(null);
  const pendingOpsRef = useRef([]);

  const members = membersState.workspaceId === workspaceId ? membersState.items : [];
  const loading = fetchState.workspaceId === workspaceId ? fetchState.loading : true;
  const loadError = fetchState.workspaceId === workspaceId ? fetchState.error : '';

  const applyMutation = (targetWorkspaceId, updater) => {
    if (targetWorkspaceId !== activeWorkspaceIdRef.current) return false;
    if (inFlightFetchRef.current !== null) {
      pendingOpsRef.current.push(updater);
    }
    setMembersState((prev) => ({
      workspaceId: targetWorkspaceId,
      items: updater(prev.workspaceId === targetWorkspaceId ? prev.items : []),
    }));
    return true;
  };

  const fetchMembers = useCallback(async (force = false) => {
    const targetWorkspaceId = workspaceId;
    const reqId = ++fetchGenerationRef.current;
    const opStartIndex = pendingOpsRef.current.length;
    inFlightFetchRef.current = reqId;
    const key = `/workspaces/${targetWorkspaceId}/members`;
    setFetchState({ workspaceId: targetWorkspaceId, loading: true, error: '' });
    try {
      const data = await cachedGet(key, () => api.get(key).then((res) => res.data), { force });
      if (reqId !== fetchGenerationRef.current || targetWorkspaceId !== activeWorkspaceIdRef.current) return;
      const ops = pendingOpsRef.current.slice(opStartIndex);
      const reconciled = ops.reduce((acc, op) => op(acc), data);
      if (ops.length > 0) {
        invalidate(key);
      }
      setMembersState({ workspaceId: targetWorkspaceId, items: reconciled });
    } catch (err) {
      if (reqId !== fetchGenerationRef.current || targetWorkspaceId !== activeWorkspaceIdRef.current) return;
      setFetchState((prev) => ({
        ...prev,
        workspaceId: targetWorkspaceId,
        error: parseApiError(err, 'Failed to load members.'),
      }));
    } finally {
      if (reqId === fetchGenerationRef.current && targetWorkspaceId === activeWorkspaceIdRef.current) {
        inFlightFetchRef.current = null;
        pendingOpsRef.current = [];
        setFetchState((prev) => ({ ...prev, workspaceId: targetWorkspaceId, loading: false }));
      }
    }
  }, [workspaceId]);

  useEffect(() => {
    activeWorkspaceIdRef.current = workspaceId;
    pendingOpsRef.current = [];
    inFlightFetchRef.current = null;
    fetchMembers();
  }, [fetchMembers, workspaceId]);

  const handleInvited = (member, targetWorkspaceId = workspaceId) => {
    setInviteWorkspaceId((prev) => (prev === targetWorkspaceId ? null : prev));
    invalidate(`/workspaces/${targetWorkspaceId}/members`);
    applyMutation(targetWorkspaceId, (prev) =>
      prev.some((m) => isSameMember(m, member))
        ? prev.map((m) => (isSameMember(m, member) ? member : m))
        : [...prev, member]
    );
  };

  const handleRoleChange = async (userId, role) => {
    const targetWorkspaceId = workspaceId;
    try {
      const response = await api.put(`/workspaces/${targetWorkspaceId}/members/${userId}`, { role });
      invalidate(`/workspaces/${targetWorkspaceId}/members`);
      applyMutation(targetWorkspaceId, (prev) =>
        prev.map((m) => (m.user_id === userId ? response.data : m))
      );
      toast.success('Role updated.');
    } catch (err) {
      toast.error(parseApiError(err, 'Failed to update role.'));
    }
  };

  const handleRemove = async (userId) => {
    const targetWorkspaceId = workspaceId;
    const ok = await confirm({
      title: 'Remove member',
      message: 'Remove this member from the workspace? They will lose access immediately.',
      confirmText: 'Remove',
      danger: true,
    });
    if (!ok) return;

    try {
      await api.delete(`/workspaces/${targetWorkspaceId}/members/${userId}`);
      invalidate(`/workspaces/${targetWorkspaceId}/members`);
      applyMutation(targetWorkspaceId, (prev) => prev.filter((m) => m.user_id !== userId));
      toast.success('Member removed.');
    } catch (err) {
      toast.error(parseApiError(err, 'Failed to remove member.'));
    }
  };

  const handleMakeOwner = async (member) => {
    const targetWorkspaceId = workspaceId;
    const ok = await confirm({
      title: 'Make owner',
      message: `Hand this workspace to ${member.email}? They become an admin and the workspace counts against their plan. You stay on as an admin, and only they can hand it back.`,
      confirmText: 'Make owner',
      danger: true,
    });
    if (!ok) return;

    try {
      const response = await api.post(`/workspaces/${targetWorkspaceId}/owner`, { user_id: member.user_id });
      invalidate(`/workspaces/${targetWorkspaceId}/members`);
      const updated = applyMutation(targetWorkspaceId, (prev) =>
        prev.map((m) => (m.user_id === member.user_id ? { ...m, role: 'admin' } : m))
      );
      if (updated) {
        onOwnerChanged?.(response.data);
      }
      toast.success(`${member.email} now owns this workspace.`);
    } catch (err) {
      toast.error(parseApiError(err, 'Failed to hand over the workspace.'));
    }
  };

  const handleDecline = async (member, opts) => {
    const targetWorkspaceId = workspaceId;
    const ok = await confirm({
      title: opts.title,
      message: opts.message,
      confirmText: opts.confirmText,
      danger: true,
    });
    if (!ok) return;

    try {
      if (member.invite_id) {
        await api.delete(`/workspaces/${targetWorkspaceId}/invites/${member.invite_id}`);
      } else {
        await api.delete(`/workspaces/${targetWorkspaceId}/members/${member.user_id}`);
      }
      invalidate(`/workspaces/${targetWorkspaceId}/members`);
      applyMutation(targetWorkspaceId, (prev) => prev.filter((m) => !isSameMember(m, member)));
      toast.success(opts.successMessage);
    } catch (err) {
      toast.error(parseApiError(err, 'Failed to cancel.'));
    }
  };

  const handleApprove = async (userId) => {
    const targetWorkspaceId = workspaceId;
    try {
      const response = await api.post(`/workspaces/${targetWorkspaceId}/members/${userId}/approve`);
      invalidate(`/workspaces/${targetWorkspaceId}/members`);
      applyMutation(targetWorkspaceId, (prev) =>
        prev.map((m) => (m.user_id === userId ? response.data : m))
      );
      toast.success('Request approved.');
    } catch (err) {
      toast.error(parseApiError(err, 'Failed to approve request.'));
    }
  };

  return (
    <section className="gc-panel">
      <div className="gc-panel-header">
        <span className="gc-panel-title">
          <Users size={15} />
          Members ({members.length})
        </span>
        {isAdmin && (
          <button className="gc-btn gc-btn-primary" onClick={() => setInviteWorkspaceId(workspaceId)} type="button">
            <UserPlus size={13} />
            Invite
          </button>
        )}
      </div>

      {loadError && (
        <div className="gc-form-error gc-flex-row-center" role="alert">
          <span>{loadError}</span>
          <button className="gc-btn" onClick={() => fetchMembers(true)} type="button">
            Retry
          </button>
        </div>
      )}

      {loading && members.length === 0 ? (
        <div className="gc-empty">Loading members...</div>
      ) : members.length === 0 ? (
        !loadError && <div className="gc-empty">No members in this workspace yet.</div>
      ) : (
        <div>
          {members.map((m) => {
            const isSelf = m.user_id === currentUserId;
            const isOwner = m.user_id === ownerId;
            const isPendingApproval = m.status === 'pending_approval';
            const isPendingAcceptance = m.status === 'pending_acceptance';
            const isPending = isPendingApproval || isPendingAcceptance;
            const canManage = isAdmin && !isSelf && !isOwner && !isPending;
            return (
              <div key={m.user_id || m.invite_id} className="gc-row">
                <div>
                  <div className="gc-row-main">{m.email}{isSelf && ' (you)'}</div>
                  <div className="gc-row-meta">
                    {isPendingApproval && (
                      <>
                        <span className="gc-badge gc-badge-viewer">Invitation sent — waiting approval</span>
                        <span>Requested role: {m.role}</span>
                      </>
                    )}
                    {isPendingAcceptance && (
                      <>
                        <span className="gc-badge gc-badge-viewer">Invite sent — awaiting acceptance</span>
                        <span>Invited as: {m.role}</span>
                      </>
                    )}
                    {!isPending && (
                      <span className={`gc-badge ${ROLE_BADGE[m.role] || 'gc-badge-member'}`}>{m.role}</span>
                    )}
                    {isOwner && (
                      <span className="gc-badge gc-badge-admin">
                        <Crown size={10} />
                        Owner
                      </span>
                    )}
                  </div>
                </div>

                {isAdmin && isPendingApproval && (
                  <div className="gc-flex-row-center">
                    <button
                      className="gc-btn gc-btn-icon gc-btn-icon-compact"
                      onClick={() => handleApprove(m.user_id)}
                      title="Approve request"
                      type="button"
                    >
                      <Check size={13} />
                    </button>
                    <button
                      className="gc-btn gc-btn-danger gc-btn-icon gc-btn-icon-compact"
                      onClick={() =>
                        handleDecline(m, {
                          title: 'Decline request',
                          message: 'Decline this join request?',
                          confirmText: 'Decline',
                          successMessage: 'Request declined.',
                        })
                      }
                      title="Decline request"
                      type="button"
                    >
                      <X size={13} />
                    </button>
                  </div>
                )}

                {isAdmin && isPendingAcceptance && (
                  <div className="gc-flex-row-center">
                    <button
                      className="gc-btn gc-btn-danger gc-btn-icon gc-btn-icon-compact"
                      onClick={() =>
                        handleDecline(m, {
                          title: 'Cancel invite',
                          message: 'Cancel this invite?',
                          confirmText: 'Cancel invite',
                          successMessage: 'Invite cancelled.',
                        })
                      }
                      title="Cancel invite"
                      type="button"
                    >
                      <X size={13} />
                    </button>
                  </div>
                )}

                {canManage && (
                  <div className="gc-flex-row-center">
                    {currentUserId === ownerId && (
                      <button
                        className="gc-btn gc-btn-icon gc-btn-icon-compact"
                        onClick={() => handleMakeOwner(m)}
                        title="Make owner"
                        type="button"
                      >
                        <Crown size={13} />
                      </button>
                    )}
                    <select
                      className="gc-select gc-select-compact"
                      value={m.role}
                      onChange={(e) => handleRoleChange(m.user_id, e.target.value)}
                    >
                      <option value="admin">Admin</option>
                      <option value="member">Member</option>
                      <option value="viewer">Viewer</option>
                    </select>
                    <button
                      className="gc-btn gc-btn-danger gc-btn-icon gc-btn-icon-compact"
                      onClick={() => handleRemove(m.user_id)}
                      title="Remove member"
                      type="button"
                    >
                      <X size={13} />
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {showInvite && (
        <InviteMemberModal
          key={workspaceId}
          workspaceId={workspaceId}
          onClose={() => setInviteWorkspaceId(null)}
          onInvited={(member) => handleInvited(member, workspaceId)}
        />
      )}
    </section>
  );
};

export default MembersTab;
