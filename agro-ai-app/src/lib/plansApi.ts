import { getAccessToken } from "./api";

// Plans (File 22) in the app: DISPLAY ONLY. Plan, credits and dates come from the server, the same account that the
// website shows. Buying is not offered in the app (Google Play billing decision pending, see PLAY_BILLING_FINDINGS.md).
const API_BASE_URL = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
const CACHE_KEY = "agro_plans_last_known";

export type CreditView = {
  label: string; label_kn: string; paid: boolean; enabled: boolean;
  limit: number | null; used: number | null; remaining: number | null; unlimited: boolean; period: string; reset_at: string | null;
};
export type PlanSnapshot = {
  enforcement: boolean;
  current_plan: { name: string; name_kn?: string | null; status: string; period_end?: string | null; cancel_at_period_end?: boolean };
  credits: { diagnose_leaf: CreditView; kisan_chat: CreditView };
  renewal: { days_left: number; remind: "d5" | "d1" | "d0" | null } | null;
};
export type PlanSnapshotResult = { data: PlanSnapshot; offline: boolean };

export class PlansError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await getAccessToken();
  if (!token) throw new PlansError("Sign in to see your plan.", 401);
  const response = await fetch(`${API_BASE_URL}/api${path}`, {
    ...init, cache: "no-store", headers: { "X-Agro-Client": "android", Authorization: `Bearer ${token}`, ...(init.headers as Record<string, string> | undefined) },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new PlansError(body?.detail?.error?.message || "Plans are not reachable right now.", response.status);
  return body as T;
}

/** The server's numbers; when offline, the last numbers the server gave (clearly marked), never invented ones. */
export async function getPlanSnapshot(): Promise<PlanSnapshotResult> {
  try {
    const data = await call<PlanSnapshot>("/plans/me");
    try { localStorage.setItem(CACHE_KEY, JSON.stringify(data)); } catch { /* private mode */ }
    return { data, offline: false };
  } catch (e) {
    if (e instanceof PlansError) throw e;           // signed out / server said no: do not show stale data
    const cached = (() => { try { return JSON.parse(localStorage.getItem(CACHE_KEY) || "null") as PlanSnapshot | null; } catch { return null; } })();
    if (cached) return { data: cached, offline: true };
    throw e;
  }
}

export const stopRenewal = () => call<{ message: string }>("/plans/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
