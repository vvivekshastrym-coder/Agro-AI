import { apiUrl, getAccessToken } from "./api";

// Address lookup and saved pickup points (/api/maps). The app never calls Google directly.
// Google's terms: show "Google Maps" next to their results, and never draw them on another company's map.

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const token = await getAccessToken();
  const headers: Record<string, string> = { "X-Agro-Client": "android" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(apiUrl(`/api/maps${path}`), {
    method, headers, cache: "no-store", body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`maps ${res.status}`);
  return (await res.json()) as T;
}

export type Suggestion = { place_id: string; text: string; main_text?: string | null };
export type Pin = { id: string; label: string; lat: number; lng: number };
type Lookup = {
  available: boolean; suggestions: Suggestion[];
  village?: string | null; district?: string | null; state?: string | null;
};

export const maps = {
  /** False when switched off, not configured, over budget or unreachable. */
  addressSearchOn: () => req<{ address_search: boolean }>("GET", "/status").then((r) => r.address_search).catch(() => false),
  autocomplete: (query: string) => req<Lookup>("POST", "/autocomplete", { query }),
  reverse: (lat: number, lng: number) => req<Lookup>("POST", "/reverse", { lat, lng }),
  pins: () => req<{ pins: Pin[] }>("GET", "/farm-pins").then((r) => r.pins),
  savePin: (label: string, lat: number, lng: number) => req<Pin>("POST", "/farm-pins", { label, lat, lng }),
  deletePin: (id: string) => req<unknown>("DELETE", `/farm-pins/${encodeURIComponent(id)}`),
};
