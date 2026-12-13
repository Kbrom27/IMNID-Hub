import React, { createContext, useContext, useState, useEffect, useCallback, useRef, useMemo } from 'react';
import {
  resolveUserPermissions,
  getModuleAccess,
  canViewModule,
  canEditModule,
  getModuleForPath,
} from '../utils/permissions';

const AuthContext = createContext(null);

// 10 minutes of user inactivity timeout; warn 60 seconds prior
const INACTIVITY_TIMEOUT_MS = 10 * 60 * 1000;
const WARNING_THRESHOLD_MS = 60 * 1000;

export const AuthProvider = ({ children }) => {
  const [token, setToken] = useState(() => localStorage.getItem('imnid_token'));
  const [user, setUser] = useState(() => {
    const saved = localStorage.getItem('imnid_user');
    try {
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [loading, setLoading] = useState(true);
  const [sessionWarningSeconds, setSessionWarningSeconds] = useState(null);
  const [activePathname, setActivePathname] = useState('/');
  const tokenRef = useRef(token);
  tokenRef.current = token;
  const warningActiveRef = useRef(false);

  const logout = useCallback((reason) => {
    setToken(null);
    setUser(null);
    setSessionWarningSeconds(null);
    warningActiveRef.current = false;
    localStorage.removeItem('imnid_token');
    localStorage.removeItem('imnid_user');
    localStorage.removeItem('imnid_last_activity');
    if (reason) {
      localStorage.setItem('imnid_session_reason', reason);
    } else {
      localStorage.removeItem('imnid_session_reason');
    }
  }, []);

  // Global 401 response interceptor for authenticated /api/* requests
  useEffect(() => {
    if (!token || typeof window === 'undefined' || typeof window.fetch !== 'function') return;
    const originalFetch = window.fetch.bind(window);
    const interceptedFetch = async (...args) => {
      const response = await originalFetch(...args);
      if (response && response.status === 401 && tokenRef.current) {
        const reqUrl = typeof args[0] === 'string' ? args[0] : args[0]?.url || '';
        const isAuthEndpoint =
          reqUrl.includes('/api/auth/login') || reqUrl.includes('/api/auth/change-password');
        if (reqUrl.includes('/api/') && !isAuthEndpoint) {
          logout('Your session has expired or been revoked. Please sign in again.');
        }
      }
      return response;
    };
    window.fetch = interceptedFetch;
    return () => {
      if (window.fetch === interceptedFetch) {
        window.fetch = originalFetch;
      }
    };
  }, [token, logout]);

  const extendSession = useCallback(async () => {
    localStorage.setItem('imnid_last_activity', Date.now().toString());
    warningActiveRef.current = false;
    setSessionWarningSeconds(null);
    if (!tokenRef.current) return;
    try {
      const res = await fetch('/api/auth/refresh', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${tokenRef.current}`,
        },
      });
      if (res.ok) {
        const data = await res.json();
        if (data?.access_token) {
          setToken(data.access_token);
          localStorage.setItem('imnid_token', data.access_token);
        }
      }
    } catch {
      // non-fatal; local activity timestamp already extended
    }
  }, []);

  useEffect(() => {
    if (token) {
      fetch('/api/auth/me', {
        headers: { 'Authorization': `Bearer ${token}` }
      })
        .then(res => {
          if (!res.ok) throw new Error('Unauthorized');
          return res.json();
        })
        .then(data => {
          setUser(data.user);
          localStorage.setItem('imnid_user', JSON.stringify(data.user));
        })
        .catch(() => {
          logout();
        })
        .finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, [token, logout]);

  // 10-Minute Inactivity Auto-Logout Monitor with 60-Second Warning Countdown
  useEffect(() => {
    if (!token) return;

    const recordActivity = () => {
      // Once the warning modal is visible, require clicking "Stay Signed In" so accidental mouse wobble doesn't silently hide it
      if (warningActiveRef.current) return;
      localStorage.setItem('imnid_last_activity', Date.now().toString());
    };

    // Initialize activity timestamp
    localStorage.setItem('imnid_last_activity', Date.now().toString());

    // Check every second when close to expiry so countdown ticks smoothly
    const checkInterval = setInterval(() => {
      const now = Date.now();
      const lastActivity = parseInt(localStorage.getItem('imnid_last_activity') || `${now}`, 10);
      const remainingMs = INACTIVITY_TIMEOUT_MS - (now - lastActivity);
      if (remainingMs <= 0) {
        warningActiveRef.current = false;
        setSessionWarningSeconds(null);
        logout('Your session has expired due to 10 minutes of inactivity. Please sign in again.');
      } else if (remainingMs <= WARNING_THRESHOLD_MS) {
        warningActiveRef.current = true;
        setSessionWarningSeconds(Math.max(1, Math.ceil(remainingMs / 1000)));
      } else if (warningActiveRef.current) {
        warningActiveRef.current = false;
        setSessionWarningSeconds(null);
      }
    }, 1000);

    // Activity events to track
    const events = ['mousedown', 'keydown', 'touchstart', 'scroll', 'click'];
    const handleActivity = () => {
      recordActivity();
    };

    events.forEach((evt) => window.addEventListener(evt, handleActivity, { passive: true }));

    // Periodic token refresh while user remains active (every 5 minutes)
    const refreshInterval = setInterval(() => {
      const now = Date.now();
      const lastActivity = parseInt(localStorage.getItem('imnid_last_activity') || `${now}`, 10);
      if (now - lastActivity < INACTIVITY_TIMEOUT_MS && tokenRef.current) {
        fetch('/api/auth/refresh', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${tokenRef.current}`
          }
        })
          .then(res => res.ok ? res.json() : null)
          .then(data => {
            if (data?.access_token) {
              setToken(data.access_token);
              localStorage.setItem('imnid_token', data.access_token);
            }
          })
          .catch(() => {});
      }
    }, 5 * 60 * 1000);

    return () => {
      clearInterval(checkInterval);
      clearInterval(refreshInterval);
      events.forEach((evt) => window.removeEventListener(evt, handleActivity));
    };
  }, [token, logout]);

  const login = async (username, password) => {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Failed to login');
    }

    const data = await res.json();
    setToken(data.access_token);
    setUser(data.user);
    localStorage.setItem('imnid_token', data.access_token);
    localStorage.setItem('imnid_user', JSON.stringify(data.user));
    localStorage.setItem('imnid_last_activity', Date.now().toString());
    localStorage.removeItem('imnid_session_reason');
    return data;
  };

  const changePassword = async (currentPassword, newPassword) => {
    const res = await fetch('/api/auth/change-password', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${token}`
      },
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Failed to update password');
    }
    const updated = { ...user, must_change_password: false };
    setUser(updated);
    localStorage.setItem('imnid_user', JSON.stringify(updated));
    return true;
  };

  const authHeader = useCallback(() => (token ? { Authorization: `Bearer ${token}` } : {}), [token]);

  const permissions = useMemo(() => resolveUserPermissions(user), [user]);
  const currentModule = useMemo(() => getModuleForPath(activePathname), [activePathname]);
  const isAdmin = user?.role === 'admin';

  const canView = useCallback((moduleKey) => canViewModule(user, moduleKey), [user]);
  const canEdit = useCallback((moduleKey) => canEditModule(user, moduleKey), [user]);
  const moduleAccess = useCallback((moduleKey) => getModuleAccess(user, moduleKey), [user]);

  // Route-aware operational permissions: any page checking `isViewer` automatically
  // respects that module's View vs Edit privilege for custom and standard accounts.
  const canEditCurrentModule = isAdmin
    ? true
    : currentModule
    ? canEditModule(user, currentModule)
    : user?.role === 'operator';
  const isViewer = !isAdmin && !canEditCurrentModule;
  const isOperator = isAdmin || canEditCurrentModule;

  return (
    <AuthContext.Provider value={{
      token,
      user,
      loading,
      login,
      changePassword,
      logout,
      authHeader,
      sessionWarningSeconds,
      extendSession,
      permissions,
      currentModule,
      setActivePathname,
      canView,
      canEdit,
      getModuleAccess: moduleAccess,
      isAdmin,
      isOperator,
      isViewer,
    }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);
