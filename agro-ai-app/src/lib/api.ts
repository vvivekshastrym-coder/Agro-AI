// Shared backend base URL, same default as martApi/droneApi/inputsApi.
export const API_BASE_URL = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");

export const apiUrl = (path: string): string => `${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`;

/**
 * Bearer token for Agro AI backend calls.
 * Google sign-in leaves a Supabase session; phone/email OTP and guest sign-in go through the backend and
 * leave only a backend token (localStorage "agroToken"). The backend accepts both. Using only the Supabase
 * session made Agro GPT, diagnosis, Mart and Drone Services tell OTP farmers to "sign in" although they were.
 */
export async function getAccessToken(): Promise<string> {
  try {
    const { supabase } = await import("./supabaseClient");
    const { data: { session } } = await supabase.auth.getSession();
    if (session?.access_token) return session.access_token;
  } catch {
    // Supabase not configured or unavailable: fall back to the backend token below.
  }
  try {
    return localStorage.getItem("agroToken") || localStorage.getItem("agro_access_token") || "";
  } catch {
    return "";
  }
}
