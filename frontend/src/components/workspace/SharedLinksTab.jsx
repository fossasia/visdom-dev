/* Copyright 2017-present, The Visdom Authors */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Copy, Link2, Lock, Trash2 } from 'lucide-react';
import { api } from '../../context/AuthContext';
import { useConfirm } from '../../context/ConfirmContext';
import { useToast } from '../toast/useToast';
import { copyToClipboard } from '../../utils/clipboard';
import { cachedGet, invalidate } from '../../utils/requestCache';
import { EXPIRY_PRESETS, ROLE_BADGE, parseApiError, resolveExpiresAt } from '../../utils/helpers';

const shareUrl = (linkId) => `${window.location.origin}/share/${linkId}`;

const SharedLinksTab = ({ workspaceId, isAdmin }) => {
  const confirm = useConfirm();
  const toast = useToast();
  const [linksState, setLinksState] = useState({ workspaceId, items: [] });
  const [fetchState, setFetchState] = useState({ workspaceId, loading: true, error: '' });
  const [role, setRole] = useState('member');
  const [expiryPreset, setExpiryPreset] = useState('none');
  const [customExpiresAt, setCustomExpiresAt] = useState('');
  const [password, setPassword] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [submittingWorkspaceId, setSubmittingWorkspaceId] = useState(null);
  const [createErrorState, setCreateErrorState] = useState({ workspaceId, message: '' });
  const [copiedState, setCopiedState] = useState({ workspaceId, id: null });
  const fetchGenerationRef = useRef(0);
  const activeWorkspaceIdRef = useRef(workspaceId);
  const inFlightFetchRef = useRef(null);
  const pendingOpsRef = useRef([]);

  const links = linksState.workspaceId === workspaceId ? linksState.items : [];
  const loading = fetchState.workspaceId === workspaceId ? fetchState.loading : true;
  const loadError = fetchState.workspaceId === workspaceId ? fetchState.error : '';
  const submitting = submittingWorkspaceId === workspaceId;
  const error = createErrorState.workspaceId === workspaceId ? createErrorState.message : '';
  const copiedId = copiedState.workspaceId === workspaceId ? copiedState.id : null;

  const applyMutation = (targetWorkspaceId, updater) => {
    if (targetWorkspaceId !== activeWorkspaceIdRef.current) return false;
    if (inFlightFetchRef.current !== null) {
      pendingOpsRef.current.push(updater);
    }
    setLinksState((prev) => ({
      workspaceId: targetWorkspaceId,
      items: updater(prev.workspaceId === targetWorkspaceId ? prev.items : []),
    }));
    return true;
  };

  const fetchLinks = useCallback(async (force = false) => {
    const targetWorkspaceId = workspaceId;
    const reqId = ++fetchGenerationRef.current;
    const opStartIndex = pendingOpsRef.current.length;
    inFlightFetchRef.current = reqId;
    const key = `/workspaces/${targetWorkspaceId}/share`;
    setFetchState({ workspaceId: targetWorkspaceId, loading: true, error: '' });
    try {
      const data = await cachedGet(key, () => api.get(key).then((res) => res.data), { force });
      if (reqId !== fetchGenerationRef.current || targetWorkspaceId !== activeWorkspaceIdRef.current) return;
      const ops = pendingOpsRef.current.slice(opStartIndex);
      const reconciled = ops.reduce((acc, op) => op(acc), data);
      if (ops.length > 0) {
        invalidate(key);
      }
      setLinksState({ workspaceId: targetWorkspaceId, items: reconciled });
    } catch (err) {
      if (reqId !== fetchGenerationRef.current || targetWorkspaceId !== activeWorkspaceIdRef.current) return;
      setFetchState((prev) => ({
        ...prev,
        workspaceId: targetWorkspaceId,
        error: parseApiError(err, 'Failed to load shared links.'),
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
    setCreateErrorState({ workspaceId, message: '' });
    setCopiedState({ workspaceId, id: null });
    fetchLinks();
  }, [fetchLinks, workspaceId]);

  const handleCreate = async (e) => {
    e.preventDefault();
    const targetWorkspaceId = workspaceId;
    setSubmittingWorkspaceId(targetWorkspaceId);
    setCreateErrorState({ workspaceId: targetWorkspaceId, message: '' });
    try {
      const response = await api.post(`/workspaces/${targetWorkspaceId}/share`, {
        role,
        expires_at: resolveExpiresAt(expiryPreset, customExpiresAt),
        password: password.trim() || null,
        invite_email: inviteEmail.trim() || null,
      });
      invalidate(`/workspaces/${targetWorkspaceId}/share`);
      const updated = applyMutation(targetWorkspaceId, (prev) =>
        prev.some((l) => l.id === response.data.id) ? prev : [...prev, response.data]
      );
      if (updated) {
        setRole('member');
        setExpiryPreset('none');
        setCustomExpiresAt('');
        setPassword('');
        setInviteEmail('');
      }
      toast.success('Share link generated.');
    } catch (err) {
      if (activeWorkspaceIdRef.current === targetWorkspaceId) {
        setCreateErrorState({
          workspaceId: targetWorkspaceId,
          message: parseApiError(err, 'Failed to generate share link.'),
        });
      }
    } finally {
      setSubmittingWorkspaceId((prev) => (prev === targetWorkspaceId ? null : prev));
    }
  };

  const handleRevoke = async (linkId) => {
    const targetWorkspaceId = workspaceId;
    const ok = await confirm({
      title: 'Revoke share link',
      message: 'Revoke this share link? Anyone using it will lose access.',
      confirmText: 'Revoke',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.delete(`/workspaces/share/${linkId}`);
      invalidate(`/workspaces/${targetWorkspaceId}/share`);
      applyMutation(targetWorkspaceId, (prev) => prev.filter((l) => l.id !== linkId));
      toast.success('Share link revoked.');
    } catch (err) { // eslint-disable-line no-unused-vars
      toast.error('Failed to revoke share link.');
    }
  };

  const handleCopy = async (link) => {
    const targetWorkspaceId = workspaceId;
    const ok = await copyToClipboard(shareUrl(link.id));
    if (ok) {
      if (activeWorkspaceIdRef.current === targetWorkspaceId) {
        setCopiedState({ workspaceId: targetWorkspaceId, id: link.id });
        setTimeout(() => {
          setCopiedState((prev) =>
            prev.workspaceId === targetWorkspaceId && prev.id === link.id
              ? { workspaceId: null, id: null }
              : prev
          );
        }, 2000);
      }
      toast.success('Share link copied to clipboard.');
    } else {
      toast.error('Could not copy automatically — copy the link manually.');
    }
  };

  return (
    <section className="gc-panel">
      <div className="gc-panel-header">
        <span className="gc-panel-title">
          <Link2 size={15} />
          Shared Links
        </span>
      </div>

      <p className="gc-panel-sub">
        Generate a link so people outside your workspace can request to join it. Opening the link sends a join
        request at the role you choose below — an admin still needs to approve it from the Members tab before
        access is granted.
      </p>

      {isAdmin && (
        <form
          onSubmit={handleCreate}
          className="gc-flex-row-end"
        >
          <div className="gc-flex-grow-140">
            <label className="gc-label">Joins as</label>
            <select className="gc-select" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="admin">Admin</option>
              <option value="member">Member</option>
              <option value="viewer">Viewer</option>
            </select>
          </div>
          <div className="gc-flex-grow-140">
            <label className="gc-label">Expires</label>
            <select className="gc-select" value={expiryPreset} onChange={(e) => setExpiryPreset(e.target.value)}>
              {EXPIRY_PRESETS.map((preset) => (
                <option key={preset.value} value={preset.value}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>
          {expiryPreset === 'custom' && (
            <div className="gc-flex-grow-180">
              <label className="gc-label">Custom date &amp; time</label>
              <input
                type="datetime-local"
                className="gc-input"
                value={customExpiresAt}
                onChange={(e) => setCustomExpiresAt(e.target.value)}
              />
            </div>
          )}
          <div className="gc-flex-grow-180">
            <label className="gc-label">Password (optional)</label>
            <input
              type="text"
              className="gc-input"
              placeholder="Leave blank for no password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          <div className="gc-flex-grow-180">
            <label className="gc-label">Email this link to (optional)</label>
            <input
              type="email"
              className="gc-input"
              placeholder="person@example.com"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
            />
          </div>
          <button type="submit" disabled={submitting} className="gc-btn gc-btn-primary gc-h-34">
            {submitting ? 'Generating...' : 'Generate Link'}
          </button>
        </form>
      )}

      {isAdmin && (
        <div className="gc-text-desc-muted gc-mt-sm">
          Note: email delivery isn't wired up to a provider yet — for now, copy the link below and send it yourself.
        </div>
      )}

      {error && <div className="gc-form-error">{error}</div>}

      {loadError && (
        <div className="gc-form-error gc-flex-row-center" role="alert">
          <span>{loadError}</span>
          <button className="gc-btn" onClick={() => fetchLinks(true)} type="button">
            Retry
          </button>
        </div>
      )}

      {loading && links.length === 0 ? (
        <div className="gc-empty">Loading shared links...</div>
      ) : links.length === 0 ? (
        !loadError && <div className="gc-empty">No active share links for this workspace.</div>
      ) : (
        <div>
          {links.map((link) => (
            <div key={link.id} className="gc-row">
              <div className="gc-min-w-0">
                <div className="gc-row-main gc-font-mono-small">
                  {shareUrl(link.id)}
                </div>
                <div className="gc-row-meta">
                  <span className={`gc-badge ${ROLE_BADGE[link.role] || 'gc-badge-member'}`}>Joins as {link.role}</span>
                  <span>{link.expires_at ? `Expires ${new Date(link.expires_at).toLocaleString()}` : 'Never expires'}</span>
                  {link.has_password && (
                    <span className="gc-badge gc-badge-viewer">
                      <Lock size={10} />
                      Protected
                    </span>
                  )}
                  {link.invite_email && <span>Sent to: {link.invite_email}</span>}
                </div>
              </div>

              <div className="gc-actions-row">
                <button className="gc-btn gc-btn-icon" onClick={() => handleCopy(link)} title="Copy link" type="button">
                  {copiedId === link.id ? <Check size={13} /> : <Copy size={13} />}
                </button>
                {isAdmin && (
                  <button
                    className="gc-btn gc-btn-danger gc-btn-icon"
                    onClick={() => handleRevoke(link.id)}
                    title="Revoke link"
                    type="button"
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
};

export default SharedLinksTab;
