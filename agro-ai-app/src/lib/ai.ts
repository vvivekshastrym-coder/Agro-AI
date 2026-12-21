import { getAccessToken } from "./api";

/**
 * AI calls go through the Agro AI backend (same service the website uses), so provider keys
 * never reach the device and the app and website give the same answers.
 */

let agroChatConversationId: string | null = null;

export const CHAT_LANGS = [
  { code: "en", label: "English" }, { code: "hi", label: "हिंदी" }, { code: "kn", label: "ಕನ್ನಡ" },
  { code: "te", label: "తెలుగు" }, { code: "ta", label: "தமிழ்" }, { code: "mr", label: "मराठी" },
  { code: "bn", label: "বাংলা" }, { code: "gu", label: "ગુજરાતી" }, { code: "pa", label: "ਪੰਜਾਬੀ" },
  { code: "ml", label: "മലയാളം" }, { code: "or", label: "ଓଡ଼ିଆ" }, { code: "as", label: "অসমীয়া" },
  { code: "ur", label: "اردو" },
];

export function chatLangCode(language: string) {
  const lang = (language || "").toLowerCase();
  if (lang.startsWith("kannada")) return "kn";
  return CHAT_LANGS.find((l) => lang === l.code || lang.startsWith(`${l.code}-`))?.code ?? "en";
}

export function setAgroChatConversation(id: string | null) {
  agroChatConversationId = id;
}

export function getAgroChatConversation() {
  return agroChatConversationId;
}

export type ChatSummary = { id: string; title: string; language: string; created_at: string | null };

async function conversationRequest(path: string, method = "GET") {
  const accessToken = await getAccessToken();
  if (!accessToken) throw new Error("Sign in to see your chats.");
  const apiBase = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
  const response = await fetch(`${apiBase}/api/agro-gpt/conversations${path}`, {
    method, headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data?.detail?.error?.message || "Could not load your chats.");
  return data;
}

export async function listAgroChats(): Promise<ChatSummary[]> {
  return (await conversationRequest("")).conversations ?? [];
}

export async function getAgroChat(id: string): Promise<Array<{ role: string; content: string }>> {
  return (await conversationRequest(`/${encodeURIComponent(id)}`)).messages ?? [];
}

export async function deleteAgroChat(id: string) {
  await conversationRequest(`/${encodeURIComponent(id)}`, "DELETE");
  if (agroChatConversationId === id) agroChatConversationId = null;
}

export async function agroChat(
  message: string,
  language: string,
  location: string,
  farmSummary?: string
) {
  void farmSummary; // the backend loads the farmer's own profile/farm context server-side
  const accessToken = await getAccessToken();
  if (!accessToken) throw new Error("Sign in to chat with Agro GPT.");
  const languageCode = chatLangCode(language);
  const apiBase = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
  const response = await fetch(`${apiBase}/api/agro-gpt/chat`, {
    method: "POST",
    headers: { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      message,
      language: languageCode,
      conversation_id: agroChatConversationId,
      context: { location },
    }),
    cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data?.detail?.error?.message || data?.detail?.message || "Agro GPT is unavailable right now. Please try again.");
  }
  if (data.conversation_id) agroChatConversationId = data.conversation_id;
  return (data.reply || data.response || "") as string;
}

export type LeafDiagnosisResult = {
  status: "ok" | "moderate_confidence" | "not_a_plant" | "needs_crop_confirmation" | "low_confidence";
  crop?: string | null;
  disease?: string;
  scientific_name?: string | null;
  severity?: string;
  confidence_category?: string;
  message?: string;
  next_action?: string;
  evidence?: string[];
  alternatives?: Array<{ name: string; why?: string }>;
  organic_treatment?: string[];
  chemical_treatment?: string[];
  chemical_guidance?: string;
  prevention?: string[];
  plant_identification?: { identification_confidence?: string; crop?: string | null; farmer_hint?: string | null };
  report?: string;
  quota?: DiagnosisQuota;
};

export type DiagnosisQuota = {
  plan: "Free";
  daily_limit: number;
  successful_diagnoses_used: number;
  remaining_diagnoses: number;
  current_date_ist: string;
  timezone: "Asia/Kolkata";
  next_reset_at: string;
};

export async function getDiagnosisQuota(): Promise<DiagnosisQuota> {
  const accessToken = await getAccessToken();
  if (!accessToken) throw new Error("Sign in to view diagnosis usage.");
  const apiBase = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
  const response = await fetch(`${apiBase}/api/diagnosis/quota`, {
    headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data?.detail?.error?.message || "Could not load diagnosis usage.");
  return data as DiagnosisQuota;
}

export async function getDiagnosisStatus(requestId: string): Promise<any> {
  const accessToken = await getAccessToken();
  if (!accessToken) throw new Error("Sign in to check diagnosis status.");

  const apiBase = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
  const response = await fetch(`${apiBase}/api/diagnosis/${encodeURIComponent(requestId)}/status`, {
    headers: { Authorization: `Bearer ${accessToken}` },
    cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data?.detail?.error?.message || "Could not fetch diagnosis status.");
  }
  return data;
}

export async function diagnoseLeaf(imageBase64: string, mediaType: string, cropHint: string, language: string, requestId: string): Promise<LeafDiagnosisResult> {
  const accessToken = await getAccessToken();
  if (!accessToken) throw new Error("Sign in to analyze a plant photo.");

  const bytes = Uint8Array.from(atob(imageBase64), (char) => char.charCodeAt(0));
  const form = new FormData();
  form.append("image", new Blob([bytes], { type: mediaType || "image/jpeg" }), "plant-photo");
  if (cropHint) form.append("crop", cropHint);
  const languageCode = language.toLowerCase().startsWith("kn") ? "kn" : language.toLowerCase().startsWith("hi") ? "hi" : "en";
  form.append("language", languageCode);

  const apiBase = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
  const response = await fetch(`${apiBase}/api/diagnosis/analyze`, {
    method: "POST",
    headers: { Authorization: `Bearer ${accessToken}`, "Idempotency-Key": requestId },
    body: form,
    cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const errCode = data?.detail?.error?.code;
    if (response.status === 409 && errCode === "DIAGNOSIS_REQUEST_IN_PROGRESS") {
      // Auto-poll status up to 6 times (12 seconds)
      for (let attempt = 0; attempt < 6; attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        try {
          const st = await getDiagnosisStatus(requestId);
          if (st.result_available && st.result) {
            return st.result as LeafDiagnosisResult;
          }
          if (st.state === "failed") {
            throw new Error(st.error_message || "Diagnosis could not be completed. Please retry.");
          }
        } catch (pollErr: any) {
          if (pollErr.message && !pollErr.message.includes("status")) {
            throw pollErr;
          }
        }
      }
    }
    const message = data?.detail?.error?.message || data?.detail?.message || "Diagnosis service is unavailable. Please retry.";
    throw new Error(message);
  }
  return data as LeafDiagnosisResult;
}

export async function mandiPrice(crop: string, state: string, language: string) {
  // Website and mobile use the same verified backend records and filters.
  void language;
  const baseUrl = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
  const params = new URLSearchParams({ state, commodity: crop });
  const response = await fetch(`${baseUrl}/api/market/mandi?${params.toString()}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`Mandi request failed (${response.status})`);
  return await response.json() as {
    available: boolean;
    source?: string;
    latest_observation_date?: string | null;
    last_retrieved_at?: string | null;
    message?: string;
    records: Array<{
      id: string; commodity: string; variety?: string; market_name: string; district?: string;
      state: string; min_price: number; max_price: number; modal_price: number; unit: string;
      price_date: string | null; metadata?: { source?: string; label?: string; stale?: boolean; retrieved_at?: string | null; freshness?: string; data_type?: string };
    }>;
  };
}

/** Open-Meteo is free, keyless, and CORS-friendly — called directly from the browser. */
export async function fetchWeather(lat: number, lon: number) {
  const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weathercode&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,precipitation,weathercode&daily=sunrise,sunset&timezone=auto&forecast_days=7`;
  const res = await fetch(url);
  if (!res.ok) throw new Error("Weather request failed");
  return res.json();
}

/** Free, keyless geocoding for turning a place name into lat/lon (Open-Meteo's own geocoder). */
export async function geocode(place: string) {
  const url = `https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(place)}&count=1&language=en&format=json`;
  const res = await fetch(url);
  if (!res.ok) throw new Error("Geocoding failed");
  const data = await res.json();
  if (!data.results || !data.results.length) throw new Error("Location not found");
  const r = data.results[0];
  return { lat: r.latitude, lon: r.longitude, label: `${r.name}, ${r.admin1 ?? ""}`.trim() };
}
