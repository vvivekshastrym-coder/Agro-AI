import { apiUrl, getAccessToken } from "./api";

// Transport (logistics core). Every status, PIN check and amount comes from the server (/api/logistics/v2).
// No maps and no online payment in this build: distance is typed in, the pre-booking fee is paid to staff.

export class LogisticsError extends Error {
  constructor(message: string, public status: number, public code?: string, public extra?: any) { super(message); }
}

async function req<T>(method: string, path: string, body?: unknown, base = "/api/logistics/v2"): Promise<T> {
  const token = await getAccessToken();
  const headers: Record<string, string> = { "X-Agro-Client": "android" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(apiUrl(`${base}${path}`), {
      method, headers, cache: "no-store",
      body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
    });
  } catch {
    // Same code either way, so driver steps are still queued; only the wording differs.
    throw new LogisticsError(
      navigator.onLine ? "Could not reach Agro AI. Please try again in a moment." : "No internet connection. Try again when you have signal.",
      0, "OFFLINE");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = data?.detail?.error;
    const msg = err?.message || (Array.isArray(data?.detail) ? "Please check the details you entered." : "Something went wrong. Please try again.");
    throw new LogisticsError(msg, res.status, err?.code, err);
  }
  return data as T;
}

export const lg = {
  get: <T>(p: string) => req<T>("GET", p),
  post: <T>(p: string, body: unknown = {}) => req<T>("POST", p, body),
};

/** The driver's own registration record (vehicles and documents), shared with the website. */
export const driverApplication = <T>() => req<T>("GET", "/me", undefined, "/api/drivers");

export const rupees = (paise?: number | null) =>
  paise === null || paise === undefined ? "-" : `₹${(paise / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

export type LgConfig = {
  booking_enabled: boolean;
  booking_phone?: string;
  booking_phone_hours?: string;
  open_districts: { state: string; district: string }[];
  fees_configured: boolean;
  vehicle_types: { key: string; label: string; fare_rule_set: boolean; bookable?: boolean }[];
  cancellation_rules: Record<string, { fee: "refund" | "keep" | "partial"; reliability_penalty: number }>;
  fare_note: string;
  fee_payment: string;
  fee_cap_km?: number;
  any_village?: boolean;
  open_villages?: { state: string; district: string; village: string; taluk: string }[];
  cancellation_charge_paise?: number;
  gst_enabled?: boolean;
};

export const STATUS_LABEL: Record<string, string> = {
  staff_review: "Staff are setting the booking fee", awaiting_fee: "Waiting for booking fee", searching: "Finding a driver", no_driver: "Staff are arranging a driver",
  assigned: "Driver on the way", arrived: "Driver has arrived", loaded: "Loaded", in_transit: "On the way to drop",
  delivered: "Delivered: pay the driver", completed: "Completed", cancelled: "Cancelled",
};

// ───────────── photos: compress on the phone before upload ─────────────

export async function compressPhoto(file: File, maxSide = 1280, quality = 0.7): Promise<Blob> {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const i = new Image();
      i.onload = () => resolve(i);
      i.onerror = reject;
      i.src = url;
    });
    const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(img.width * scale);
    canvas.height = Math.round(img.height * scale);
    canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
    return await new Promise<Blob>((resolve) => canvas.toBlob((b) => resolve(b || file), "image/jpeg", quality));
  } catch {
    return file;
  } finally {
    URL.revokeObjectURL(url);
  }
}

// ───────────── driver offline queue (status steps and photos) ─────────────
// PINs typed offline are kept only until they are sent; the phone never holds PIN hashes.

const QUEUE_KEY = "agro_lg_driver_queue_v1";
export type QueuedEvent = {
  client_event_id: string; booking_id: string; happened_at: string;
  type: "arrive" | "pickup_pin" | "propose_rate" | "start" | "drop_pin" | "deliver" | "fare_received" | "photo";
  pin?: string; amount_paise?: number; method?: "cash" | "upi"; kind?: string; data_url?: string;
};

export function readQueue(): QueuedEvent[] {
  try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]"); } catch { return []; }
}
function writeQueue(q: QueuedEvent[]) {
  try { localStorage.setItem(QUEUE_KEY, JSON.stringify(q)); } catch { /* storage full: the step stays on screen */ }
}
export function clearQueue() { writeQueue([]); }

export function enqueue(ev: Omit<QueuedEvent, "client_event_id" | "happened_at">) {
  const id = (crypto as any).randomUUID ? (crypto as any).randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  writeQueue([...readQueue(), { ...ev, client_event_id: id, happened_at: new Date().toISOString() }]);
}

const blobToDataUrl = (b: Blob) => new Promise<string>((resolve) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result));
  r.readAsDataURL(b);
});

export async function queuePhoto(bookingId: string, kind: string, blob: Blob) {
  enqueue({ booking_id: bookingId, type: "photo", kind, data_url: await blobToDataUrl(blob) });
}

export async function uploadPhoto(bookingId: string, kind: string, blob: Blob) {
  const form = new FormData();
  form.append("kind", kind);
  form.append("taken_at", new Date().toISOString());
  form.append("file", blob, `${kind}.jpg`);
  return req<{ id: string }>("POST", `/driver/trips/${bookingId}/photos`, form);
}

/** Sends everything queued, oldest first. Photos go before the steps that need them. Returns rejected items. */
export async function flushQueue(): Promise<{ sent: number; rejected: { type: string; code?: string }[] }> {
  const q = readQueue();
  if (!q.length) return { sent: 0, rejected: [] };
  const remaining: QueuedEvent[] = [];
  let sent = 0;
  for (const p of q.filter((e) => e.type === "photo")) {
    try {
      const blob = await (await fetch(p.data_url!)).blob();
      await uploadPhoto(p.booking_id, p.kind!, blob);
      sent++;
    } catch (e: any) {
      if (e?.code === "OFFLINE") remaining.push(p);
    }
  }
  const steps = q.filter((e) => e.type !== "photo").map(({ data_url, kind, ...rest }) => rest);
  const rejected: { type: string; code?: string }[] = [];
  if (steps.length) {
    try {
      const res = await req<{ results: { client_event_id: string; result: string; code?: string }[] }>(
        "POST", "/driver/sync", { events: steps });
      for (const r of res.results) {
        if (r.result === "rejected") rejected.push({ type: steps.find((s) => s.client_event_id === r.client_event_id)?.type || "", code: r.code });
        else sent++;
      }
    } catch (e: any) {
      if (e?.code === "OFFLINE") remaining.push(...q.filter((e2) => e2.type !== "photo"));
    }
  }
  writeQueue(remaining);
  return { sent, rejected };
}
