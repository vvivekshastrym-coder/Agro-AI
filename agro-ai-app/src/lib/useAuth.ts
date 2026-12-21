import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { Session, User } from "@supabase/supabase-js";
import { supabase, isSupabaseConfigured } from "./supabaseClient";
import { apiUrl } from "./api";
import { getFarmerProfile } from "./farmerProfile";

export type AuthStatus = "loading" | "signedOut" | "signedIn";

export interface AccountSecurityState {
  sign_in_method: string;
  phone_verified: boolean;
  phone_verified_at: string | null;
  email_verified: boolean;
  email_verified_at: string | null;
  google_linked: boolean;
  phone_masked: string | null;
  email_masked: string | null;
  is_guest: boolean;
  phone?: string | null;
  email?: string | null;
  full_name?: string | null;
}

interface AuthContextValue {
  status: AuthStatus;
  session: Session | null;
  loading: boolean;
  user: User | null;
  isPhoneVerified: boolean;
  isEmailVerified: boolean;
  accountSecurity: AccountSecurityState | null;
  refreshAccountSecurity: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);
const AUTH_CHANGE_EVENT = "agro:auth-changed";

function getStoredBackendToken(): string {
  try {
    return localStorage.getItem("agroToken") || localStorage.getItem("agro_access_token") || "";
  } catch {
    return "";
  }
}

function buildSyntheticUser(me: Record<string, unknown>): User {
  const id = String(me.farmer_id || me.id || "farmer");
  const fullName = String(me.full_name || "Farmer");
  return {
    id,
    app_metadata: {},
    user_metadata: {
      full_name: fullName,
      name: fullName,
      avatar_url: me.avatar_url || "",
      is_guest: Boolean(me.is_guest),
    },
    aud: "authenticated",
    created_at: new Date().toISOString(),
    email: me.email ? String(me.email) : undefined,
    phone: me.phone ? String(me.phone) : undefined,
    phone_confirmed_at: me.phone_verified ? (String(me.phone_verified_at || new Date().toISOString())) : undefined,
    email_confirmed_at: me.email_verified ? (String(me.email_verified_at || new Date().toISOString())) : undefined,
  } as User;
}

function syncLocalAuthStorage(token: string, userObj: { id: string; email?: string | null; phone?: string | null; name?: string | null; avatar?: string | null; isGuest?: boolean }) {
  try {
    localStorage.setItem("agroToken", token);
    localStorage.setItem("agroAuth", userObj.isGuest ? "guest" : "true");
    localStorage.setItem(
      "agroUser",
      JSON.stringify({
        id: userObj.id,
        email: userObj.email ?? "",
        phone: userObj.phone ?? "",
        name: userObj.name || userObj.email?.split("@")[0] || "Farmer",
        avatar: userObj.avatar || "",
      }),
    );
  } catch {
    // Ignore storage quota / private mode errors
  }
}

function clearLocalAuthStorage() {
  try {
    localStorage.removeItem("agroToken");
    localStorage.removeItem("agro_access_token");
    localStorage.removeItem("agroAuth");
    localStorage.removeItem("agroUser");
  } catch {
    // Ignore storage errors
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [backendUser, setBackendUser] = useState<User | null>(null);
  const [accountSecurity, setAccountSecurity] = useState<AccountSecurityState | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchBackendIdentity = useCallback(async (tokenOverride?: string): Promise<boolean> => {
    const tok = tokenOverride || getStoredBackendToken();
    if (!tok) {
      setBackendUser(null);
      setAccountSecurity(null);
      return false;
    }
    try {
      // A stalled network must not leave "Signing you in..." on screen forever.
      const res = await fetch(apiUrl("/api/auth/me"), {
        headers: { Authorization: `Bearer ${tok}` },
        signal: AbortSignal.timeout(10000),
      });
      if (!res.ok) {
        if (res.status === 401) clearLocalAuthStorage();
        setBackendUser(null);
        setAccountSecurity(null);
        return false;
      }
      const me = await res.json();
      setAccountSecurity({
        sign_in_method: me.sign_in_method || "Signed in",
        phone_verified: Boolean(me.phone_verified),
        phone_verified_at: me.phone_verified_at || null,
        email_verified: Boolean(me.email_verified),
        email_verified_at: me.email_verified_at || null,
        google_linked: Boolean(me.google_linked),
        phone_masked: me.phone_masked || null,
        email_masked: me.email_masked || null,
        is_guest: Boolean(me.is_guest),
        phone: me.phone || null,
        email: me.email || null,
        full_name: me.full_name || null,
      });
      setBackendUser(buildSyntheticUser(me));
      return true;
    } catch {
      return false;
    }
  }, []);

  const refreshAccountSecurity = useCallback(async () => {
    const activeToken = session?.access_token || getStoredBackendToken();
    if (activeToken) {
      await fetchBackendIdentity(activeToken);
    }
  }, [session?.access_token, fetchBackendIdentity]);

  useEffect(() => {
    let mounted = true;

    // Last-resort guard: whatever hangs below, stop showing the loading screen after 15s.
    const failSafe = window.setTimeout(() => { if (mounted) setLoading(false); }, 15000);

    async function bootstrap() {
      if (isSupabaseConfigured) {
        try {
          const { data } = await Promise.race([
            supabase.auth.getSession(),
            new Promise<never>((_, reject) => window.setTimeout(() => reject(new Error("session timeout")), 8000)),
          ]);
          if (!mounted) return;
          const currentSession = data?.session ?? null;
          if (currentSession?.user && currentSession.access_token) {
            setSession(currentSession);
            syncLocalAuthStorage(currentSession.access_token, {
              id: currentSession.user.id,
              email: currentSession.user.email,
              phone: currentSession.user.phone,
              name: currentSession.user.user_metadata?.full_name || currentSession.user.user_metadata?.name,
              avatar: currentSession.user.user_metadata?.avatar_url,
            });
            await fetchBackendIdentity(currentSession.access_token);
            if (mounted) setLoading(false);
            return;
          }
        } catch {
          // Fall through to backend token check
        }
      }

      await fetchBackendIdentity();
      if (mounted) setLoading(false);
    }

    bootstrap();

    const sub = isSupabaseConfigured
      ? supabase.auth.onAuthStateChange((event, nextSession) => {
          if (!mounted) return;
          setSession(nextSession);
          if (event === "SIGNED_OUT") {
            setBackendUser(null);
            setAccountSecurity(null);
            clearLocalAuthStorage();
            setLoading(false);
          } else if (nextSession?.user && nextSession.access_token) {
            syncLocalAuthStorage(nextSession.access_token, {
              id: nextSession.user.id,
              email: nextSession.user.email,
              phone: nextSession.user.phone,
              name: nextSession.user.user_metadata?.full_name || nextSession.user.user_metadata?.name,
              avatar: nextSession.user.user_metadata?.avatar_url,
            });
            fetchBackendIdentity(nextSession.access_token).finally(() => {
              if (mounted) setLoading(false);
            });
          }
        })
      : null;

    const onCustomAuth = () => {
      fetchBackendIdentity().finally(() => {
        if (mounted) setLoading(false);
      });
    };
    window.addEventListener(AUTH_CHANGE_EVENT, onCustomAuth);

    return () => {
      mounted = false;
      window.clearTimeout(failSafe);
      sub?.data.subscription.unsubscribe();
      window.removeEventListener(AUTH_CHANGE_EVENT, onCustomAuth);
    };
  }, [fetchBackendIdentity]);

  const effectiveUser = session?.user ?? backendUser;
  const authStatus: AuthStatus = loading
    ? "loading"
    : effectiveUser
      ? "signedIn"
      : "signedOut";

  const value: AuthContextValue = {
    status: authStatus,
    session,
    loading,
    user: effectiveUser,
    isPhoneVerified: Boolean(accountSecurity?.phone_verified || session?.user?.phone_confirmed_at),
    isEmailVerified: Boolean(accountSecurity?.email_verified || session?.user?.email_confirmed_at),
    accountSecurity,
    refreshAccountSecurity,
  };

  return React.createElement(AuthContext.Provider, { value }, children);
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}

export function formatOAuthError(
  error: unknown,
  description?: string | null,
): string {
  const rawMessage =
    typeof error === "string"
      ? error
      : error instanceof Error
        ? error.message
        : (error as { message?: string } | null)?.message || "";
  const combined = `${rawMessage} ${description || ""}`.toLowerCase();

  if (combined.includes("state has expired") || combined.includes("expired")) {
    return "Your Google sign-in session expired or timed out. Please try signing in again.";
  }
  if (
    combined.includes("access_denied") ||
    combined.includes("cancel") ||
    combined.includes("denied")
  ) {
    return "Google sign-in was cancelled. You can try again or verify with Mobile or Email OTP.";
  }
  if (
    combined.includes("provider is not enabled") ||
    combined.includes("unsupported provider")
  ) {
    return "Google sign-in is currently disabled. Please verify with Mobile or Email OTP.";
  }
  if (
    combined.includes("invalid_client") ||
    combined.includes("client_id") ||
    combined.includes("unauthorized_client")
  ) {
    return "Google sign-in configuration is invalid. Please verify with Mobile or Email OTP.";
  }
  if (
    combined.includes("redirect_uri_mismatch") ||
    combined.includes("redirect")
  ) {
    return "Sign-in redirect URL mismatch. Please verify with Mobile or Email OTP.";
  }
  if (
    combined.includes("fetch") ||
    combined.includes("network") ||
    combined.includes("timeout")
  ) {
    return "Network connection error. Please check your internet connection and try again.";
  }
  return "Unable to complete Google sign-in. Please verify with Mobile or Email OTP.";
}

export function normalizeNationalPhone(raw: string): string {
  const trimmed = (raw || "").trim();
  const compact = trimmed.replace(/[\s\-().]/g, "");
  if (compact.startsWith("+") && !compact.startsWith("+91")) return "";
  if (compact.startsWith("00") && !compact.startsWith("0091")) return "";
  let digits = compact.replace(/\D/g, "");
  if (digits.length === 14 && (digits.startsWith("9191") || digits.startsWith("0091"))) {
    digits = digits.slice(4);
  } else if (digits.length === 13 && digits.startsWith("910")) {
    digits = digits.slice(3);
  } else if (digits.length === 12 && digits.startsWith("91")) {
    digits = digits.slice(2);
  } else if (digits.length === 11 && digits.startsWith("0")) {
    digits = digits.slice(1);
  }
  return /^[6-9]\d{9}$/.test(digits) ? digits : "";
}

export function formatE164Phone(raw: string): string {
  const national = normalizeNationalPhone(raw);
  return national ? `+91${national}` : "";
}

export function maskPhone(fullPhone: string): string {
  const digits = fullPhone.replace(/\D/g, "");
  if (digits.length >= 10) {
    const last4 = digits.slice(-4);
    return `+91 ******${last4}`;
  }
  return fullPhone;
}

export function maskEmail(rawEmail: string): string {
  const clean = (rawEmail || "").trim().toLowerCase();
  if (!clean.includes("@")) return clean;
  const [local, domain] = clean.split("@");
  if (local.length <= 2) return `${local[0] || ""}***@${domain}`;
  return `${local[0]}***${local[local.length - 1]}@${domain}`;
}

export interface Msg91WidgetConfig {
  widget_id: string;
  token_auth: string;
}

export interface OtpPublicConfig {
  sms_degraded: boolean;
  email_degraded: boolean;
  cooldown_seconds: number;
  otp_length: number;
  expiry_minutes: number;
  support_email: string;
  turnstile_site_key?: string | null;
  widget?: Msg91WidgetConfig | null;
}

export async function fetchOtpPublicConfig(): Promise<OtpPublicConfig | null> {
  try {
    const res = await fetch(apiUrl("/api/auth/otp-config"));
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function signInWithPhone(
  rawPhone: string,
  opts?: { role?: "farmer" | "driver"; intent?: "signin" | "link" },
): Promise<{
  error?: string;
  suggestEmailOtp?: boolean;
  smsDegraded?: boolean;
  retryAfterSeconds?: number;
  phoneMasked?: string;
}> {
  const phone = formatE164Phone(rawPhone);
  if (!phone) {
    return { error: "Enter a valid 10-digit Indian mobile number starting with 6–9." };
  }

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (opts?.intent === "link") {
    const tok = getStoredBackendToken();
    if (tok) headers.Authorization = `Bearer ${tok}`;
  }

  try {
    const res = await fetch(apiUrl("/api/auth/phone-otp/send"), {
      method: "POST",
      headers,
      body: JSON.stringify({
        phone,
        role: opts?.role || "farmer",
        intent: opts?.intent || "signin",
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const errObj = data?.detail?.error || {};
      const isRateOrInput = res.status === 429 || res.status === 400;
      return {
        error:
          errObj.message ||
          (isRateOrInput
            ? "Please wait before requesting another code."
            : "We couldn't send an SMS right now. Verify with your email instead."),
        suggestEmailOtp: !isRateOrInput || Boolean(errObj.suggest_email_otp),
        smsDegraded: Boolean(errObj.sms_degraded),
        retryAfterSeconds: errObj.retry_after_seconds,
      };
    }
    return { phoneMasked: data.phone_masked };
  } catch {
    return {
      error: "We couldn't send an SMS right now. Verify with your email instead.",
      suggestEmailOtp: true,
    };
  }
}

export async function verifyPhoneOtp(
  rawPhone: string,
  token: string,
  opts?: { role?: "farmer" | "driver"; intent?: "signin" | "link" },
): Promise<{
  session: Record<string, unknown> | null;
  user: User | null;
  isNewUser?: boolean;
  error?: string;
}> {
  const phone = formatE164Phone(rawPhone);
  const cleanToken = token.trim();

  if (!phone) {
    return { session: null, user: null, error: "Enter a valid 10-digit Indian mobile number." };
  }
  if (!/^\d{6}$/.test(cleanToken)) {
    return { session: null, user: null, error: "Please enter the complete 6-digit OTP code." };
  }

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (opts?.intent === "link") {
    const tok = getStoredBackendToken();
    if (tok) headers.Authorization = `Bearer ${tok}`;
  }

  try {
    const res = await fetch(apiUrl("/api/auth/phone-otp/verify"), {
      method: "POST",
      headers,
      body: JSON.stringify({
        phone,
        otp: cleanToken,
        role: opts?.role || "farmer",
        intent: opts?.intent || "signin",
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const errObj = data?.detail?.error || {};
      return {
        session: null,
        user: null,
        error: errObj.message || "Incorrect or expired verification code.",
      };
    }

    const u = buildSyntheticUser(data.user || {});
    if (data.access_token) {
      syncLocalAuthStorage(data.access_token, {
        id: u.id,
        email: u.email,
        phone: u.phone,
        name: u.user_metadata?.full_name,
        isGuest: false,
      });
      window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
    }
    return { session: data, user: u, isNewUser: Boolean(data.is_new_user) };
  } catch {
    return {
      session: null,
      user: null,
      error: "Network error during verification. Please try again.",
    };
  }
}

export async function signInWithEmail(
  email: string,
  opts?: { role?: "farmer" | "driver"; intent?: "signin" | "link" },
): Promise<{ emailMasked?: string; cooldownSeconds?: number }> {
  const cleanEmail = (email || "").trim().toLowerCase();
  if (!/^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,24}$/.test(cleanEmail)) {
    throw new Error("Enter a valid email address.");
  }

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (opts?.intent === "link") {
    const tok = getStoredBackendToken();
    if (tok) headers.Authorization = `Bearer ${tok}`;
  }

  const res = await fetch(apiUrl("/api/auth/email-otp/send"), {
    method: "POST",
    headers,
    body: JSON.stringify({
      email: cleanEmail,
      role: opts?.role || "farmer",
      intent: opts?.intent || "signin",
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const errObj = data?.detail?.error || {};
    throw new Error(
      errObj.message ||
        "We couldn't send a verification email right now. Please try again or contact agroai2050@gmail.com.",
    );
  }
  return { emailMasked: data.email_masked, cooldownSeconds: data.cooldown_seconds || 60 };
}

export async function verifyEmailOtp(
  email: string,
  token: string,
  opts?: { role?: "farmer" | "driver"; intent?: "signin" | "link" },
): Promise<{ user: User | null; isNewUser?: boolean; error?: string }> {
  const cleanEmail = (email || "").trim().toLowerCase();
  const cleanToken = (token || "").trim();
  if (!/^\d{6}$/.test(cleanToken)) {
    return { user: null, error: "Please enter the complete 6-digit verification code." };
  }

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (opts?.intent === "link") {
    const tok = getStoredBackendToken();
    if (tok) headers.Authorization = `Bearer ${tok}`;
  }

  try {
    const res = await fetch(apiUrl("/api/auth/email-otp/verify"), {
      method: "POST",
      headers,
      body: JSON.stringify({
        email: cleanEmail,
        otp: cleanToken,
        role: opts?.role || "farmer",
        intent: opts?.intent || "signin",
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const errObj = data?.detail?.error || {};
      return {
        user: null,
        error: errObj.message || "Incorrect or expired verification code.",
      };
    }

    const u = buildSyntheticUser(data.user || {});
    if (data.access_token) {
      syncLocalAuthStorage(data.access_token, {
        id: u.id,
        email: u.email,
        phone: u.phone,
        name: u.user_metadata?.full_name,
        isGuest: false,
      });
      window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
    }
    return { user: u, isNewUser: Boolean(data.is_new_user) };
  } catch {
    return { user: null, error: "Network error during verification. Please try again." };
  }
}

export async function signInAsGuestFarmer(): Promise<{ error?: string }> {
  try {
    const res = await fetch(apiUrl("/api/auth/guest-session"), { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.access_token) {
      return { error: data?.detail?.error?.message || "Could not start guest session right now." };
    }
    const u = buildSyntheticUser(data.user || { farmer_id: "guest", full_name: "Guest Farmer", is_guest: true });
    syncLocalAuthStorage(data.access_token, {
      id: u.id,
      name: "Guest Farmer",
      isGuest: true,
    });
    window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
    return {};
  } catch {
    return { error: "Network error while starting guest session." };
  }
}

export async function checkUserOnboardingStatus(
  userId: string,
): Promise<"complete" | "draft" | "none"> {
  if (!isSupabaseConfigured) return "complete";
  if (!userId || userId.startsWith("guest")) return "none";
  try {
    // getFarmerProfile reads Supabase for Google sessions and the backend for phone/email OTP sessions.
    const profile = await getFarmerProfile(userId);
    if (!profile) return "none";
    return profile.onboarding_status === "complete" ? "complete" : "draft";
  } catch {
    return "none";
  }
}

export async function signOut() {
  clearLocalAuthStorage();
  if (isSupabaseConfigured) {
    try {
      await supabase.auth.signOut();
    } catch {
      // ignore
    }
  }
  window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
}
