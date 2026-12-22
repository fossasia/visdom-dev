/* Copyright 2017-present, The Visdom Authors */
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { clearAppStorage } from '../utils/storage';
import { clearRequestCache } from '../utils/requestCache';

const AuthContext = createContext(null);

const resetClientState = () => {
  clearAppStorage();
  clearRequestCache();
};

const AUTH_CHECK_TIMEOUT_MS = 10000;
const PEER_REFRESH_RECOVERY_TIMEOUT_MS = 1000;
const PEER_REFRESH_RESULT_MAX_AGE_MS = AUTH_CHECK_TIMEOUT_MS;
const PEER_REFRESH_STORAGE_KEY = 'visdom-auth-refresh-result';

let refreshPromise = null;
const refreshChannel = typeof BroadcastChannel === 'undefined'
  ? null
  : new BroadcastChannel('visdom-auth-refresh');

const refreshRequestId = () => (
  globalThis.crypto?.randomUUID?.() || (() => {
    const bytes = new Uint8Array(16);
    if (globalThis.crypto?.getRandomValues) globalThis.crypto.getRandomValues(bytes);
    else for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  })()
);

const decodeTokenClaims = (token) => {
  try {
    const encoded = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    return JSON.parse(atob(encoded.padEnd(encoded.length + ((4 - (encoded.length % 4)) % 4), '=')));
  } catch {
    return null;
  }
};

const matchesRefreshIdentity = (event, expectedIdentity) => {
  if (!event?.accessToken || !expectedIdentity) return false;
  const identity = decodeTokenClaims(event.accessToken);
  return identity?.sub === expectedIdentity.sub
    && (!expectedIdentity.sid || identity.sid === expectedIdentity.sid);
};

const readStoredPeerRefresh = (expectedIdentity) => {
  try {
    const result = JSON.parse(localStorage.getItem(PEER_REFRESH_STORAGE_KEY));
    if (result && Date.now() - result.createdAt < PEER_REFRESH_RESULT_MAX_AGE_MS
      && matchesRefreshIdentity(result, expectedIdentity)) return result;
  } catch {
    // Storage may be unavailable or contain malformed data.
  }
  return null;
};

const publishPeerRefresh = (accessToken) => {
  const result = { type: 'refresh-succeeded', accessToken, createdAt: Date.now() };
  refreshChannel?.postMessage(result);
  try { localStorage.setItem(PEER_REFRESH_STORAGE_KEY, JSON.stringify(result)); } catch {
    // Storage is only a fallback; BroadcastChannel remains sufficient.
  }
};

const waitForPeerRefresh = (expectedIdentity) => {
  const stored = readStoredPeerRefresh(expectedIdentity);
  let resolvePeer;
  let timer;
  let settled = false;
  const promise = new Promise((resolve) => {
    resolvePeer = resolve;
  });
  const onMessage = (event) => {
    if (event.data?.type === 'refresh-succeeded' && matchesRefreshIdentity(event.data, expectedIdentity)) {
      finish(event.data);
    }
  };
  const onStorage = () => finish(readStoredPeerRefresh(expectedIdentity));
  const finish = (result) => {
    if (settled) return;
    settled = true;
    clearTimeout(timer);
    refreshChannel?.removeEventListener('message', onMessage);
    if (typeof window !== 'undefined') window.removeEventListener('storage', onStorage);
    resolvePeer(result);
  };
  refreshChannel?.addEventListener('message', onMessage);
  if (typeof window !== 'undefined') window.addEventListener('storage', onStorage);
  if (stored) finish(stored);
  return {
    promise,
    recover: () => {
      if (settled) return promise;
      const current = readStoredPeerRefresh(expectedIdentity);
      if (current) finish(current);
      else timer = setTimeout(() => finish(readStoredPeerRefresh(expectedIdentity)), PEER_REFRESH_RECOVERY_TIMEOUT_MS);
      return promise;
    },
    cleanup: () => finish(null),
  };
};

const refreshSession = (expectedIdentity = null) => {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    const requestId = refreshRequestId();
    const peerRefresh = waitForPeerRefresh(expectedIdentity);
    const config = {
      withCredentials: true,
      timeout: AUTH_CHECK_TIMEOUT_MS,
      headers: { 'X-Refresh-Request-ID': requestId },
    };
    try {
      const response = await axios.post('/api/v1/auth/refresh', {}, config);
      publishPeerRefresh(response.data.access_token);
      return response;
    } catch (error) {
      if (error.response?.status === 401) {
        const peer = await peerRefresh.recover();
        if (peer?.accessToken) return { data: { access_token: peer.accessToken } };
        // Another tab may have replaced the shared cookie without a channel
        // event. Retry against that cookie before declaring the session dead.
        const retry = await axios.post('/api/v1/auth/refresh', {}, config);
        publishPeerRefresh(retry.data.access_token);
        return retry;
      }
      if (error.response || !['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT'].includes(error.code)) {
        throw error;
      }
      // The commit may have succeeded even if its response was lost. Reusing
      // the same operation ID safely returns that committed replacement.
      try {
        const retry = await axios.post('/api/v1/auth/refresh', {}, config);
        publishPeerRefresh(retry.data.access_token);
        return retry;
      } catch (retryError) {
        if (retryError.response?.status === 401) {
          const peer = await peerRefresh.recover();
          if (peer?.accessToken) return { data: { access_token: peer.accessToken } };
        }
        throw retryError;
      }
    } finally {
      peerRefresh.cleanup();
      refreshPromise = null;
    }
  })();
  return refreshPromise;
};

async function restoreSession() {
  try {
    let expectedIdentity = null;
    try { expectedIdentity = JSON.parse(sessionStorage.getItem('visdom-auth-refresh-identity')); } catch { /* unavailable */ }
    const refreshed = await refreshSession(expectedIdentity);
    const token = refreshed.data.access_token;
    try { sessionStorage.setItem('visdom-auth-refresh-identity', JSON.stringify(decodeTokenClaims(token))); } catch { /* unavailable */ }
    const profile = await axios.get('/api/v1/auth/me', {
      headers: { Authorization: `Bearer ${token}` },
      timeout: AUTH_CHECK_TIMEOUT_MS,
    });
    return { token, user: profile.data };
  } catch {
    return null;
  }
}

// eslint-disable-next-line react-refresh/only-export-components
export const api = axios.create({
  baseURL: '/api/v1',
  withCredentials: true,
});

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [accessToken, setAccessToken] = useState(null);
  const [loading, setLoading] = useState(true);
  const initialSession = useRef(null);
  const checkInitialSession = useCallback(() => {
    if (!initialSession.current) initialSession.current = restoreSession();
    return initialSession.current;
  }, []);

  useEffect(() => {
    const requestInterceptor = api.interceptors.request.use(
      (config) => {
        if (accessToken) {
          config.headers['Authorization'] = `Bearer ${accessToken}`;
        }
        return config;
      },
      (error) => Promise.reject(error)
    );

    return () => {
      api.interceptors.request.eject(requestInterceptor);
    };
  }, [accessToken]);

  useEffect(() => {
    const responseInterceptor = api.interceptors.response.use(
      (response) => response,
      async (error) => {
        const originalRequest = error.config;
        
        if (error.response?.status === 401 && !originalRequest._retry) {
          originalRequest._retry = true;
          try {
            const authorization = originalRequest.headers?.Authorization || '';
            const expectedIdentity = decodeTokenClaims(authorization.replace(/^Bearer\s+/i, ''));
            const refreshResponse = await refreshSession(expectedIdentity);
            const newAccessToken = refreshResponse.data.access_token;
            
            setAccessToken(newAccessToken);
            
            originalRequest.headers['Authorization'] = `Bearer ${newAccessToken}`;
            return api(originalRequest);
          } catch (refreshError) {
            resetClientState();
            setAccessToken(null);
            setUser(null);
            return Promise.reject(refreshError);
          }
        }
        return Promise.reject(error);
      }
    );

    return () => {
      api.interceptors.response.eject(responseInterceptor);
    };
  }, []);

  useEffect(() => {
    let active = true;
    checkInitialSession().then((session) => {
      if (!active) return;
      setAccessToken(session?.token ?? null);
      setUser(session?.user ?? null);
      setLoading(false);
    });
    return () => { active = false; };
  }, [checkInitialSession]);

  const login = async (email, password) => {
    // A refresh rotates both cookies, so it must finish before new credentials are sent.
    await checkInitialSession();
    resetClientState();

    const params = new URLSearchParams();
    params.append('username', email);
    params.append('password', password);

    const loginResponse = await axios.post('/api/v1/auth/login', params, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      withCredentials: true,
    });

    const token = loginResponse.data.access_token;
    setAccessToken(token);
    try { sessionStorage.setItem('visdom-auth-refresh-identity', JSON.stringify(decodeTokenClaims(token))); } catch { /* unavailable */ }

    const userResponse = await axios.get('/api/v1/auth/me', {
      headers: { Authorization: `Bearer ${token}` }
    });
    setUser(userResponse.data);
    return { ...userResponse.data, deletion_cancelled: Boolean(loginResponse.data.deletion_cancelled) };
  };

  const register = async (email, password, username) => {
    const response = await axios.post('/api/v1/auth/register', { email, password, username: username || undefined });
    return response.data;
  };

  const logout = async () => {
    await checkInitialSession();
    try {
      await api.post('/auth/logout');
    } catch (e) {  
      console.error('Logout error', e);
    } finally {
      resetClientState();
      setAccessToken(null);
      setUser(null);
    }
  };

  return (
    <AuthContext.Provider
      value={{ user, accessToken, loading, login, register, logout, setUser, setAccessToken }}
    >
      {children}
    </AuthContext.Provider>
  );
};

// eslint-disable-next-line react-refresh/only-export-components
export const useAuth = () => useContext(AuthContext);
