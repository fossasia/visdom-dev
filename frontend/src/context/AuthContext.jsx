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

let refreshPromise = null;
const refreshChannel = typeof BroadcastChannel === 'undefined'
  ? null
  : new BroadcastChannel('visdom-auth-refresh');

const peerRefreshState = {
  active: false,
  succeededAt: 0,
  result: null,
};
const peerRefreshWaiters = new Set();

refreshChannel?.addEventListener('message', (event) => {
  if (event.data?.type === 'refresh-started') {
    peerRefreshState.active = true;
    peerRefreshState.succeededAt = 0;
    peerRefreshState.result = null;
  } else if (event.data?.type === 'refresh-succeeded') {
    peerRefreshState.active = false;
    peerRefreshState.succeededAt = Date.now();
    peerRefreshState.result = event.data;
    for (const waiter of peerRefreshWaiters) {
      clearTimeout(waiter.timer);
      waiter.resolve(event.data);
    }
    peerRefreshWaiters.clear();
  }
});

const refreshRequestId = () => {
  const cryptoApi = globalThis.crypto;
  if (cryptoApi?.randomUUID) return cryptoApi.randomUUID();

  const bytes = new Uint8Array(16);
  if (cryptoApi?.getRandomValues) cryptoApi.getRandomValues(bytes);
  else bytes.forEach((_, index) => { bytes[index] = Math.floor(Math.random() * 256); });
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
};

const waitForPeerRefresh = (requestStartedAt) => {
  if (!refreshChannel || !peerRefreshState.active) {
    return peerRefreshState.succeededAt >= requestStartedAt
      ? Promise.resolve(peerRefreshState.result)
      : Promise.resolve(null);
  }
  return new Promise((resolve) => {
    const waiter = {
      resolve,
      timer: setTimeout(() => {
        peerRefreshWaiters.delete(waiter);
        resolve(null);
      }, AUTH_CHECK_TIMEOUT_MS),
    };
    peerRefreshWaiters.add(waiter);
  });
};

const refreshSession = () => {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    const requestStartedAt = Date.now();
    const requestId = refreshRequestId();
    const config = {
      withCredentials: true,
      timeout: AUTH_CHECK_TIMEOUT_MS,
      headers: { 'X-Refresh-Request-ID': requestId },
    };
    try {
      refreshChannel?.postMessage({ type: 'refresh-started' });
      const response = await axios.post('/api/v1/auth/refresh', {}, config);
      refreshChannel?.postMessage({ type: 'refresh-succeeded', accessToken: response.data.access_token });
      return response;
    } catch (error) {
      if (error.response?.status === 401) {
        const peer = await waitForPeerRefresh(requestStartedAt);
        if (peer?.accessToken) return { data: { access_token: peer.accessToken } };
        throw error;
      }
      if (error.response || !['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT'].includes(error.code)) {
        throw error;
      }
      // The commit may have succeeded even if its response was lost. Reusing
      // the same operation ID safely returns that committed replacement.
      try {
        const retry = await axios.post('/api/v1/auth/refresh', {}, config);
        refreshChannel?.postMessage({ type: 'refresh-succeeded', accessToken: retry.data.access_token });
        return retry;
      } catch (retryError) {
        if (retryError.response?.status === 401) {
          const peer = await waitForPeerRefresh(requestStartedAt);
          if (peer?.accessToken) return { data: { access_token: peer.accessToken } };
        }
        throw retryError;
      }
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
};

async function restoreSession() {
  try {
    const refreshed = await refreshSession();
    const token = refreshed.data.access_token;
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
            const refreshResponse = await refreshSession();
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
