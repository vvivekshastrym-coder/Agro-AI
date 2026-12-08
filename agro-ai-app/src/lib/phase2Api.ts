import { getAccessToken } from "./api";
import { diagnoseLeaf, type LeafDiagnosisResult } from "./ai";

/** Phase 2: the app reads the same backend tables as the website (schemes, About, diagnosis history). */
const apiBase = () => ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");

async function get<T>(path: string, auth = false): Promise<T> {
  const headers: Record<string, string> = {};
  if (auth) {
    const token = await getAccessToken();
    if (!token) throw new Error("Sign in to see this.");
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`${apiBase()}${path}`, { headers, cache: "no-store" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail?.error?.message || data?.detail || "Could not load. Check your connection.");
  return data as T;
}

// ── schemes ────────────────────────────────────────────────────────────────
export type Scheme = {
  id: string; slug: string; title: string; short_description: string; benefit_summary: string;
  benefit_amount?: string | null; category: string; level: string; state?: string | null;
  required_documents: string[]; key_highlights: string[]; application_portal: string;
  official_source_url: string; last_verified_at: string | null; needs_recheck: boolean;
  recheck_note: string | null; disclaimer: string;
};

export const listSchemes = (state?: string) =>
  get<Scheme[]>(`/api/schemes${state ? `?state=${encodeURIComponent(state)}` : ""}`);

export async function reportSchemeOutdated(slug: string, note: string) {
  const token = await getAccessToken();
  const res = await fetch(`${apiBase()}/api/schemes/${encodeURIComponent(slug)}/report-outdated`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify({ note }),
  });
  if (res.status === 429) throw new Error("Too many reports. Try again in a few minutes.");
  if (!res.ok) throw new Error("Could not send the report. Check your connection.");
}

// ── About ──────────────────────────────────────────────────────────────────
export type ContentPage = { available: boolean; title?: string; body?: string; updated_at?: string; message?: string };
export const getAboutPage = (locale: string) => get<ContentPage>(`/api/content/about?locale=${encodeURIComponent(locale)}`);

// ── diagnosis history (same list on the website and in the app) ───────────
export type DiagnosisHistoryItem = {
  id: string; created_at: string | null; crop: string | null; disease: string | null; scientific_name: string | null;
  confidence: number | null; severity: string | null; evidence: string[]; organic_treatment: string[];
  chemical_treatment: string[]; prevention: string[];
};

export const getDiagnosisHistory = () => get<{ items: DiagnosisHistoryItem[] }>("/api/diagnosis/history/summary", true);

export async function deleteDiagnosis(id: string) {
  const token = await getAccessToken();
  if (!token) throw new Error("Sign in first.");
  const res = await fetch(`${apiBase()}/api/diagnosis/history/${encodeURIComponent(id)}`, {
    method: "DELETE", headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Could not delete. Check your connection.");
}

export async function exportDiagnosisHistory() {
  const token = await getAccessToken();
  if (!token) throw new Error("Sign in first.");
  const res = await fetch(`${apiBase()}/api/diagnosis/history/export.csv`, { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) throw new Error("Could not download. Check your connection.");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "agro-ai-diagnosis-history.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// ── offline diagnosis queue ────────────────────────────────────────────────
// A photo taken without signal is kept on the phone and sent later with the SAME request id, so the server
// never charges or stores it twice (the analyze endpoint is idempotent on Idempotency-Key).
const QUEUE_KEY = "agro_diag_queue_v1";
const QUEUE_MAX = 3;
type Queued = { requestId: string; base64: string; mediaType: string; cropHint: string; lang: string; at: number };

function readQueue(): Queued[] {
  try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]"); } catch { return []; }
}
function writeQueue(q: Queued[]) { localStorage.setItem(QUEUE_KEY, JSON.stringify(q)); }

export const queuedDiagnosisCount = () => readQueue().length;

export function queueDiagnosis(item: Omit<Queued, "at">): boolean {
  const q = readQueue().filter((x) => x.requestId !== item.requestId);
  if (q.length >= QUEUE_MAX) return false;
  try {
    writeQueue([...q, { ...item, at: Date.now() }]);
    return true;
  } catch {
    return false; // phone storage full
  }
}

export function isNetworkError(err: unknown) {
  return !navigator.onLine || (err instanceof TypeError && /fetch|network/i.test(String(err.message)));
}

/** Sends waiting photos. Returns the results that came back. Items that fail for a non-network reason are dropped. */
export async function flushDiagnosisQueue(): Promise<LeafDiagnosisResult[]> {
  if (!navigator.onLine) return [];
  const done: LeafDiagnosisResult[] = [];
  for (const item of readQueue()) {
    try {
      done.push(await diagnoseLeaf(item.base64, item.mediaType, item.cropHint, item.lang, item.requestId));
      writeQueue(readQueue().filter((x) => x.requestId !== item.requestId));
    } catch (err) {
      if (isNetworkError(err)) break;
      writeQueue(readQueue().filter((x) => x.requestId !== item.requestId));
    }
  }
  return done;
}
