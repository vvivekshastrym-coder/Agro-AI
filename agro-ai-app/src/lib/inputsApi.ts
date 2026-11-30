const API_BASE_URL = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");

export type InputProduct = {
  product_id: string;
  title: string;
  category: "Seed" | "Fertilizer" | "Pesticide";
  brand?: string | null;
  manufacturer?: string | null;
  pack_size?: string | null;
  pack_size_value?: number | null;
  unit?: string | null;
  suitable_crops: string[];
  current_price: number;
  currency: string;
  price_per_unit?: number | null;
  price_status: string;
  price_verified_at?: string | null;
  price_source_url?: string | null;
  registration_reference?: string | null;
  in_stock?: boolean | null;
  seller_name: string;
  seller?: { district?: string | null; state?: string | null };
  metadata?: { data_source?: string | null; source_url?: string | null };
};

export type InputsQuery = {
  category?: string;
  query?: string;
  crop?: string;
  brand?: string;
  location?: string;
  min_price?: number;
  max_price?: number;
  sort?: "price" | "relevance";
  page?: number;
  page_size?: number;
};

export type InputsResponse = {
  total: number;
  page: number;
  page_size: number;
  products: InputProduct[];
  data_status: "available" | "empty";
  message: string;
};

export async function fetchInputProducts(query: InputsQuery, signal?: AbortSignal): Promise<InputsResponse> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const response = await fetch(`${API_BASE_URL}/api/market/inputs?${params}`, { signal, cache: "no-store" });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body?.detail?.message || body?.message || "Unable to load agricultural products.");
  if (!Array.isArray(body?.products)) throw new Error("The product service returned an invalid response.");
  return body as InputsResponse;
}
