import React, { createContext, useContext, useEffect, useState } from 'react';
import { adminFetch, resolveAdminApiUrl } from '../lib/api';

export type AdminRole =
  | 'super_admin'
  | 'admin'
  | 'supervisor'
  | 'staff'
  | 'plan_manager'
  | 'payment_manager'
  | 'payment_staff'
  | 'support_agent'
  | 'content_manager'
  | 'listing_reviewer'
  | 'seller_reviewer'
  | 'analyst';

export type HierarchyLevel = 'SUPER_ADMIN_HEAD' | 'ADMIN' | 'SUPERVISOR' | 'STAFF';

export interface AdminProfile {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: AdminRole;
  hierarchy_level: HierarchyLevel;
  permissions: Record<string, string[]>;
  authorized_modules: string[];
  departments?: string[];
  team_id?: string | null;
  is_active: boolean;
  mfa_verified: boolean;
}

interface AdminAuthContextType {
  user: any | null;
  profile: AdminProfile | null;
  token: string | null;
  loading: boolean;
  submitting: boolean;
  error: string | null;
  isSuperAdmin: boolean;
  isAdminOrAbove: boolean;
  mfaRequired: boolean;
  hasPermission: (module: string, action: string) => boolean;
  mfaMode: 'verify' | 'enroll' | null;
  enrollment: { secret: string; otpauth_uri: string } | null;
  enrollmentKeyRequired: boolean;
  startEnrollment: (enrollmentKey?: string) => Promise<boolean>;
  cancelMfa: () => void;
  login: (email: string, password?: string) => Promise<void>;
  logout: () => Promise<void>;
  logoutAllDevices: () => Promise<void>;
  verifyMfa: (code: string) => Promise<boolean>;
  refreshProfile: () => Promise<void>;
}

const AdminAuthContext = createContext<AdminAuthContextType | undefined>(undefined);

type Challenge = { kind: 'verify' | 'enroll'; token: string };

const errorMessage = (data: any, fallback: string): string => {
  const d = data?.detail;
  if (typeof d === 'string') return d;
  return d?.error?.message || fallback;
};

const clearLegacyToken = () => {
  try {
    localStorage.removeItem('agro_admin_token');
  } catch {
    // ignore storage errors
  }
};

export const AdminAuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<any | null>(null);
  const [profile, setProfile] = useState<AdminProfile | null>(null);
  // The session is an HttpOnly cookie the browser holds; JavaScript never sees a bearer token.
  const [token] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [enrollment, setEnrollment] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [enrollmentKeyRequired, setEnrollmentKeyRequired] = useState<boolean>(false);
  const mfaRequired = challenge !== null;

  const clearLocal = () => {
    clearLegacyToken();
    setUser(null);
    setProfile(null);
    setChallenge(null);
    setEnrollment(null);
    setEnrollmentKeyRequired(false);
  };

  const cancelMfa = () => {
    setChallenge(null);
    setEnrollment(null);
    setEnrollmentKeyRequired(false);
    setError(null);
  };

  const fetchAdminRole = async (userHint?: any): Promise<boolean> => {
    try {
      const res = await adminFetch('/api/admin/me');
      if (!res.ok) return false; // 404 = not signed in / not an admin; deliberately indistinguishable
      const data = await res.json();
      const roleVal = (data.role || 'staff') as AdminRole;
      const hLevel: HierarchyLevel =
        data.hierarchy_level ||
        (roleVal === 'super_admin' ? 'SUPER_ADMIN_HEAD' : roleVal === 'admin' ? 'ADMIN' : 'STAFF');
      setProfile({
        id: data.id || data.user_id,
        user_id: data.user_id,
        email: data.email,
        full_name: data.full_name || data.email?.split('@')[0] || 'Administrator',
        role: roleVal,
        hierarchy_level: hLevel,
        permissions: data.permissions || {},
        authorized_modules: data.authorized_modules || [],
        departments: data.departments || [],
        team_id: data.team_id || null,
        is_active: data.is_active ?? true,
        mfa_verified: true,
      });
      setUser(userHint || { id: data.user_id, email: data.email, full_name: data.full_name });
      setChallenge(null);
      setEnrollment(null);
      setEnrollmentKeyRequired(false);
      setError(null);
      return true;
    } catch (err) {
      console.error('Failed to verify admin status:', err);
      return false;
    }
  };

  const checkSession = async () => {
    setLoading(true);
    clearLegacyToken();
    try {
      const ok = await fetchAdminRole();
      if (!ok) clearLocal();
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    checkSession();
  }, []);

  const post = async (path: string, payload: unknown) => {
    const res = await adminFetch(path, { method: 'POST', body: JSON.stringify(payload) });
    const data = await res.json().catch(() => ({}));
    return { res, data };
  };

  const finishLogin = async (data: any) => {
    const ok = await fetchAdminRole(data?.user);
    if (!ok) throw new Error('Signed in, but the session cookie was not accepted. Check that cookies are enabled.');
  };

  const login = async (email: string, password?: string) => {
    if (submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const { res, data } = await post('/api/admin/login', { email: email.trim(), password: password || '' });
      if (!res.ok) {
        const msg = errorMessage(data, 'Authentication failed.');
        setError(msg);
        throw new Error(msg);
      }
      if (data.status === 'mfa_required') {
        setEnrollmentKeyRequired(false);
        setChallenge({ kind: 'verify', token: data.mfa_token });
        return;
      }
      if (data.status === 'mfa_enrollment_required') {
        setEnrollmentKeyRequired(Boolean(data.enrollment_key_required));
        setChallenge({ kind: 'enroll', token: data.enroll_token });
        return;
      }
      await finishLogin(data);
    } finally {
      setSubmitting(false);
    }
  };

  const startEnrollment = async (enrollmentKey?: string): Promise<boolean> => {
    if (!challenge || challenge.kind !== 'enroll' || submitting) return false;
    setSubmitting(true);
    try {
      const { res, data } = await post('/api/admin/mfa/enroll/start', {
        enroll_token: challenge.token,
        ...(enrollmentKey ? { enrollment_key: enrollmentKey } : {}),
      });
      if (!res.ok) {
        setError(errorMessage(data, 'Could not start authenticator setup.'));
        return false;
      }
      setError(null);
      setEnrollment({ secret: data.secret, otpauth_uri: data.otpauth_uri });
      return true;
    } finally {
      setSubmitting(false);
    }
  };

  const verifyMfa = async (code: string): Promise<boolean> => {
    if (!challenge || submitting) return false;
    setSubmitting(true);
    try {
      const cleanCode = code.replace(/\D/g, '').slice(0, 6);
      const enrolling = challenge.kind === 'enroll';
      const { res, data } = await post(
        enrolling ? '/api/admin/mfa/enroll/confirm' : '/api/admin/mfa/verify',
        enrolling ? { enroll_token: challenge.token, code: cleanCode } : { mfa_token: challenge.token, code: cleanCode },
      );
      if (!res.ok) {
        setError(errorMessage(data, 'Invalid or expired authentication code.'));
        return false;
      }
      try {
        await finishLogin(data);
        return true;
      } catch (err: any) {
        setError(err.message);
        return false;
      }
    } finally {
      setSubmitting(false);
    }
  };

  const logout = async () => {
    try {
      await post('/api/admin/logout', {});
    } catch {
      // server-side cookie clearing is best effort; local state is cleared regardless
    }
    clearLocal();
    setError(null);
  };

  const logoutAllDevices = async () => {
    try {
      await post('/api/admin/sessions/revoke-all', {});
    } catch {
      // continue local cleanup
    }
    clearLocal();
    setError(null);
  };

  // Idle timeout mirrors the server (default 15 min here; the server enforces its own 20-min sliding limit)
  useEffect(() => {
    if (!user || !profile) return;
    const idleMs = Number((import.meta as any).env?.VITE_ADMIN_IDLE_TIMEOUT_MS || 900000);
    if (!Number.isFinite(idleMs) || idleMs <= 0) return;
    let timer = window.setTimeout(() => {
      logout();
    }, idleMs);
    const reset = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        logout();
      }, idleMs);
    };
    const events = ['mousemove', 'keydown', 'click', 'scroll', 'touchstart'];
    events.forEach((ev) => window.addEventListener(ev, reset, { passive: true }));
    return () => {
      window.clearTimeout(timer);
      events.forEach((ev) => window.removeEventListener(ev, reset));
    };
  }, [user, profile]);

  const isSuperAdmin = profile?.role === 'super_admin' || profile?.hierarchy_level === 'SUPER_ADMIN_HEAD';
  const isAdminOrAbove = isSuperAdmin || profile?.role === 'admin' || profile?.hierarchy_level === 'ADMIN';

  const hasPermission = (module: string, action: string): boolean => {
    if (!profile) return false;
    if (profile.role === 'super_admin' || profile.hierarchy_level === 'SUPER_ADMIN_HEAD') return true;
    const modPerms = profile.permissions?.[module];
    if (Array.isArray(modPerms)) {
      return modPerms.includes(action);
    }
    return false;
  };

  return (
    <AdminAuthContext.Provider
      value={{
        user,
        profile,
        token,
        loading,
        submitting,
        error,
        isSuperAdmin,
        isAdminOrAbove,
        mfaRequired,
        mfaMode: challenge ? challenge.kind : null,
        enrollment,
        enrollmentKeyRequired,
        startEnrollment,
        cancelMfa,
        hasPermission,
        login,
        logout,
        logoutAllDevices,
        verifyMfa,
        refreshProfile: checkSession,
      }}
    >
      {children}
    </AdminAuthContext.Provider>
  );
};

export const useAdminAuth = () => {
  const context = useContext(AdminAuthContext);
  if (!context) {
    throw new Error('useAdminAuth must be used within an AdminAuthProvider');
  }
  return context;
};
