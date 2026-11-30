import { supabase } from "./supabaseClient";

/**
 * All AI calls go through Supabase Edge Functions so the Anthropic API key
 * never reaches the browser. Each function reads ANTHROPIC_API_KEY from
 * Supabase secrets (see the functions under supabase/functions and the README).
 */

export async function agroChat(
  message: string,
  language: string,
  location: string,
  farmSummary?: string
) {
  const { data, error } = await supabase.functions.invoke("agro-chat", {
    body: { message, language, location, farmSummary }
  });
  if (error) throw error;
  return data.reply as string;
}

export async function diagnoseLeaf(imageBase64: string, mediaType: string, cropHint: string, language: string) {
  const { data, error } = await supabase.functions.invoke("diagnose-leaf", {
    body: { imageBase64, mediaType, cropHint, language }
  });
  if (error) throw error;
  return data as { severity: string; report: string };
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
      price_date: string | null; metadata?: { source?: string; retrieved_at?: string | null; freshness?: string; data_type?: string };
    }>;
  };
}

/** Open-Meteo is free, keyless, and CORS-friendly — called directly from the browser. */
export async function fetchWeather(lat: number, lon: number) {
  const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weathercode&timezone=auto&forecast_days=5`;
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
