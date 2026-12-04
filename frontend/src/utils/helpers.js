/* Copyright 2017-present, The Visdom Authors */

export const ROLE_BADGE = {
  admin: 'gc-badge-admin',
  member: 'gc-badge-member',
  viewer: 'gc-badge-viewer',
};

export const parseApiError = (err, defaultMsg = 'An error occurred.') => {
  const detail = err?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    return (
      detail
        .map((d) => (typeof d?.msg === 'string' ? d.msg.trim() : ''))
        .filter(Boolean)
        .join(', ') || defaultMsg
    );
  }
  return defaultMsg;
};

const PROXIED_PREFIX = '/vis/';

const isSameOriginPath = (path) => /^\/(?![/\\])/.test(path);

export const resolvePostAuthTarget = (location) => {
  const next = new URLSearchParams(location?.search || '').get('next');
  if (next && isSameOriginPath(next)) return next;
  return location?.state?.from || '/';
};

export const redirectAfterAuth = (target, navigate) => {
  const safeTarget = typeof target === 'string' && target.trim() ? target : '/';
  if (safeTarget.startsWith(PROXIED_PREFIX)) {
    window.location.assign(safeTarget);
    return;
  }
  navigate(safeTarget, { replace: true });
};

export const EXPIRY_PRESETS = [
  { value: 'none', label: 'No expiration' },
  { value: '7', label: '7 days' },
  { value: '30', label: '30 days' },
  { value: '60', label: '60 days' },
  { value: '90', label: '90 days' },
  { value: 'custom', label: 'Custom...' },
];

export const resolveExpiresAt = (preset, customValue) => {
  if (preset === 'none') return null;
  if (preset === 'custom') {
    if (!customValue) return null;
    const date = new Date(customValue);
    return Number.isNaN(date.getTime()) ? null : date.toISOString();
  }
  const trimmed = typeof preset === 'string' ? preset.trim() : preset;
  const days =
    typeof trimmed === 'number'
      ? trimmed
      : typeof trimmed === 'string' && /^-?\d+$/.test(trimmed)
      ? Number(trimmed)
      : NaN;
  if (!Number.isInteger(days)) return null;
  const date = new Date();
  date.setDate(date.getDate() + days);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
};

export const describeExpiry = (expiresAt) => {
  if (!expiresAt) return { text: 'Never expires', isExpired: false };
  const date = new Date(expiresAt);
  if (Number.isNaN(date.getTime())) {
    return { text: 'Unknown expiration', isExpired: false };
  }
  const isExpired = date.getTime() < Date.now();
  return {
    text: `${isExpired ? 'Expired' : 'Expires'} ${date.toLocaleDateString()}`,
    isExpired,
  };
};
