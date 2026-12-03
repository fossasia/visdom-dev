/* Copyright 2017-present, The Visdom Authors */

export const ROLE_BADGE = {
  admin: 'gc-badge-admin',
  member: 'gc-badge-member',
  viewer: 'gc-badge-viewer',
};

export const parseApiError = (err, defaultMsg = 'An error occurred.') => {
  const detail = err.response?.data?.detail;
  if (typeof detail === 'string') {
    return detail;
  }
  if (Array.isArray(detail)) {
    return detail.map((d) => d.msg).join(', ');
  }
  return defaultMsg;
};

export const isAdminTarget = (target) => {
  const path = target.split(/[?#]/)[0];
  return path === '/admin' || path.startsWith('/admin/');
};

const isSameOriginPath = (path) =>
  typeof path === 'string' && /^\/(?![/\\])/.test(path) && !/[\r\n\t]/.test(path);

export const resolvePostAuthTarget = (location, fallback = '/') => {
  const next = new URLSearchParams(location.search).get('next');
  if (isSameOriginPath(next)) {
    // The browser keeps a bookmark's fragment when the server redirects to login.
    return location.hash && !next.includes('#') ? next + location.hash : next;
  }
  const from = location.state?.from;
  return isSameOriginPath(from) ? from : fallback;
};

export const redirectAfterAuth = (target, navigate) => {
  if (target.startsWith('/vis/') || isAdminTarget(target)) {
    window.location.assign(target);
    return;
  }
  navigate(target, { replace: true });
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
    return customValue ? new Date(customValue).toISOString() : null;
  }
  const date = new Date();
  date.setDate(date.getDate() + parseInt(preset, 10));
  return date.toISOString();
};

export const describeExpiry = (expiresAt) => {
  if (!expiresAt) return { text: 'Never expires', isExpired: false };
  const date = new Date(expiresAt);
  const isExpired = date.getTime() < Date.now();
  return {
    text: `${isExpired ? 'Expired' : 'Expires'} ${date.toLocaleDateString()}`,
    isExpired,
  };
};
