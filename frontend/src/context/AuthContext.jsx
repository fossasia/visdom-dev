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

async function restoreSession() {
  try {
    const refreshed = await axios.post('/api/v1/auth/refresh', {}, {
      withCredentials: true, timeout: AUTH_CHECK_TIMEOUT_MS,
    });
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
            const refreshResponse = await axios.post('/api/v1/auth/refresh', {}, { withCredentials: true, timeout: AUTH_CHECK_TIMEOUT_MS });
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
