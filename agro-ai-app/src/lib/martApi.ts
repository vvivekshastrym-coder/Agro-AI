import { getAccessToken } from "./api";

// Agro AI Mart — typed client for the shared catalogue API (/api/mart/v1).
// The website (mart.html) calls exactly the same endpoints; the server decides visibility, prices and flags.
const API_BASE_URL = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");

export type MartAccess = {
  platform: "web" | "app";
  mode: "full" | "preview_app_required" | "disabled";
  ordering: { enabled: boolean; message: string };
};

export type MartCategory = {
  id: string; slug: string; name: string; icon: string; parent_id: string | null; regulated: boolean;
  sort_order: number; local_names: Record<string, string>; product_count: number;
};

export type MartPhoto = { id: string; url: string; original_url: string; is_primary: boolean; width: number | null; height: number | null };

export type MartProduct = {
  id: string; product_code: string; name: string; brand: string | null; description: string | null;
  category: Omit<MartCategory, "product_count"> | null; unit: string; pack_size: string | null; min_order_qty: number;
  price_paise: number; price_display: string; mrp_paise: number | null; mrp_display: string | null; discount_percent: number | null;
  stock_status: "in_stock" | "low_stock" | "out_of_stock";
  attributes: { key: string; label: string; value: string | number | boolean }[];
  claims: string[]; photos: MartPhoto[]; rating: number | null; rating_count: number; service_pincodes: string[];
  seller: { seller_code: string; business_name: string; legal_name: string; seller_type: string; city: string;
            district: string; state: string; pincode: string; gstin: string | null } | null;
  returns: { allowed: boolean | null; window_hours: number | null } | null;
  approved_at: string | null; notice: string;
};

export type MartConfig = {
  access: MartAccess;
  compliance: { legal_review_pending: boolean; policies_url: string;
                grievance_contact: Record<string, string> | null; grievance_message: string | null };
};

export type MartQuery = {
  q?: string; category?: string; sort?: "newest" | "price_asc" | "price_desc" | "name";
  in_stock?: boolean; pincode?: string; page?: number; page_size?: number;
  min_price_paise?: number; max_price_paise?: number; seller_type?: "general" | "fertilizer_only";
};

export class MartError extends Error {
  constructor(message: string, public status: number, public code?: string) { super(message); }
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_BASE_URL}/api/mart/v1${path}`, {
    signal, cache: "no-store", headers: { "X-Agro-Client": "android" },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const err = body?.detail?.error;
    throw new MartError(err?.message || "Agro AI Mart is not reachable right now.", response.status, err?.code);
  }
  return body as T;
}

export const mediaUrl = (url: string) => (url.startsWith("/") ? `${API_BASE_URL}${url}` : url);
export const fetchMartConfig = (signal?: AbortSignal) => get<MartConfig>("/config", signal);
export const fetchMartCategories = (signal?: AbortSignal) =>
  get<{ access: MartAccess; categories: MartCategory[] }>("/categories", signal);
export function fetchMartProducts(query: MartQuery, signal?: AbortSignal) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== "" && v !== false) params.set(k, String(v));
  return get<{ access: MartAccess; items: MartProduct[]; total: number; page: number; page_size: number }>(`/products?${params}`, signal);
}
export const fetchMartProduct = (id: string, signal?: AbortSignal) =>
  get<{ access: MartAccess; product: MartProduct }>(`/products/${encodeURIComponent(id)}`, signal);

// ─── Phase 2: cart, checkout, orders, support (signed-in; same endpoints as the website) ────────────
// Prices, totals, tax, stock and payment status are decided by the server. A payment is confirmed only by the
// server (gateway signature + lookup, or webhook) — never by the app.

export type CartLine = {
  product_id: string; qty: number; name: string | null; unit_price_paise: number | null; price_seen_paise: number;
  price_changed: boolean; line_total_paise: number; available: boolean; problem: string | null;
};
export type Cart = { access: MartAccess; items: CartLine[]; seller: { seller_code: string; business_name: string } | null;
  items_total_paise: number; items_total_display: string; has_problems: boolean; price_changed: boolean };
export type Serviceability = { pincode: string; serviceable: boolean; pod_available: boolean; delivery_fee_paise: number | null; eta_days: number | null };
export type Address = { id: string; name: string; phone: string; line1: string; line2: string | null; landmark: string | null;
  city: string; district: string; state: string; pincode: string; serviceability: Serviceability };
export type Quote = { items_total_paise: number; delivery_fee_paise: number; total_paise: number; total_display: string;
  gst_included_paise: number; price_changes: { product_id: string; name: string; old_price_paise: number; new_price_paise: number }[];
  payment_methods: { online: boolean; pod: boolean }; eta_days: number | null };
export type OrderItem = { product_id: string; name: string; qty: number; unit_price_paise: number; line_total_paise: number;
  returns_allowed: boolean; return_window_hours: number };
export type Order = {
  id: string; order_number: string; status: string; status_label: string; payment_method: "online" | "pod"; payment_status: string;
  items: OrderItem[]; total_paise: number; total_display: string; delivery_fee_paise: number; gst_included_paise: number;
  delivery: { status: string; courier: string | null; tracking_number: string | null } | null;
  refunds: { amount_paise: number; status: string }[]; timeline: { status: string; label: string; at: string }[];
  reservation_expires_at: string | null; invoice_number: string | null; can_cancel: boolean; can_return: boolean; created_at: string;
};
export type Invoice = {
  invoice_number: string; title: string; issued_at: string; supply_type: "intra" | "inter";
  seller: { legal_name: string; business_name: string; gstin: string | null; address: string };
  buyer: Record<string, string | null>;
  platform: { platform_legal_name?: string | null; platform_gstin?: string | null; platform_address?: string | null; invoice_footer?: string | null } | null;
  lines: { name: string; hsn_code: string | null; qty: number; unit: string; unit_price_paise: number; taxable_paise: number;
    gst_rate_bps: number; cgst_paise: number; sgst_paise: number; igst_paise: number; total_paise: number }[];
  totals: { items_total_paise: number; delivery_fee_paise: number; tax_total_paise: number; grand_total_paise: number; order_number: string };
};
export type PaymentStart = { provider: "cashfree"; mode: "sandbox" | "production"; payment_session_id: string; gateway_order_id: string; amount_paise: number; currency: string };
export type Ticket = { id: string; ticket_number: string; topic: string; subject: string; status: string; order_number?: string;
  messages?: { author: "customer" | "admin"; body: string; at: string }[] };

async function authed<T>(path: string, init: RequestInit = {}): Promise<T> {
  const accessToken = await getAccessToken();
  if (!accessToken) throw new MartError("Sign in to order from Agro AI Mart.", 401, "SIGN_IN_REQUIRED");
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${accessToken}`);
  headers.set("X-Agro-Client", "android");
  if (init.body) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API_BASE_URL}/api/mart/v1${path}`, { ...init, headers, cache: "no-store" });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const err = body?.detail?.error;
    throw new MartError(err?.message || "Agro AI Mart could not complete that request.", response.status, err?.code);
  }
  return body as T;
}

export async function sellerRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  return authed<T>(`/seller${path}`, init);
}

export async function uploadSellerFile<T>(path: string, field: string, file: File, extra: Record<string, string> = {}): Promise<T> {
  const accessToken = await getAccessToken();
  if (!accessToken) throw new MartError("Sign in to manage your seller account.", 401, "SIGN_IN_REQUIRED");
  const body = new FormData();
  body.set(field, file);
  Object.entries(extra).forEach(([key, value]) => body.set(key, value));
  const response = await fetch(`${API_BASE_URL}/api/mart/v1${path}`, {
    method: "POST", body, cache: "no-store",
    headers: { Authorization: `Bearer ${accessToken}`, "X-Agro-Client": "android" },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const err = result?.detail?.error;
    throw new MartError(err?.message || "The seller upload could not be completed.", response.status, err?.code);
  }
  return result as T;
}

const post = <T,>(path: string, body: unknown, headers?: Record<string, string>) =>
  authed<T>(path, { method: "POST", body: JSON.stringify(body), headers });

export const fetchCart = () => authed<Cart>("/cart");
export const addToCart = (product_id: string, qty: number) => post<Cart>("/cart/items", { product_id, qty });
export const setCartQty = (product_id: string, qty: number) =>
  authed<Cart>(`/cart/items/${encodeURIComponent(product_id)}`, { method: "PATCH", body: JSON.stringify({ qty }) });
export const fetchAddresses = () => authed<{ addresses: Address[] }>("/addresses");
export const addAddress = (a: Omit<Address, "id" | "serviceability" | "line2" | "landmark"> & { line2?: string }) => post<Address>("/addresses", a);
export const fetchQuote = (address_id: string) => post<{ quote: Quote }>("/checkout/quote", { address_id });
export const placeOrder = (body: { address_id: string; payment_method: "online" | "pod"; expected_total_paise: number }, idempotencyKey: string) =>
  post<{ order: Order; payment: PaymentStart | null }>("/checkout", body, { "Idempotency-Key": idempotencyKey });
export const verifyPayment = (orderId: string, gatewayOrderId: string) =>
  post<{ result: string; order: Order }>(`/orders/${encodeURIComponent(orderId)}/payment/verify`, { gateway_order_id: gatewayOrderId });
export const fetchOrders = () => authed<{ orders: Order[]; total: number }>("/orders");
export const fetchOrder = (id: string) => authed<{ order: Order }>(`/orders/${encodeURIComponent(id)}`);
export const fetchInvoice = (id: string) => authed<{ invoice: Invoice }>(`/orders/${encodeURIComponent(id)}/invoice`);
export const cancelOrder = (id: string, reason: string) => post<{ order: Order }>(`/orders/${encodeURIComponent(id)}/cancel`, { reason });
export const requestReturn = (id: string, reason: string) => post<{ order: Order }>(`/orders/${encodeURIComponent(id)}/return`, { reason });
export const fetchTickets = () => authed<{ tickets: Ticket[] }>("/support/tickets");
export const fetchTicket = (id: string) => authed<{ ticket: Ticket }>(`/support/tickets/${encodeURIComponent(id)}`);
export const createTicket = (t: { topic: string; subject: string; message: string; order_id?: string }) => post<{ ticket: Ticket }>("/support/tickets", t);
export const replyTicket = (id: string, message: string) => post<{ ticket: Ticket }>(`/support/tickets/${encodeURIComponent(id)}/messages`, { message });
export const fetchOrderDelivery = (orderId: string) => authed<{ delivery: any }>(`/orders/${encodeURIComponent(orderId)}/delivery`);
export const openOrderDispute = (orderId: string, body: { category: string; description: string; claimed_amount_paise: number }) =>
  post<{ dispute: any }>(`/orders/${encodeURIComponent(orderId)}/disputes`, body);
export const fetchMyDisputes = () => authed<{ disputes: any[] }>("/disputes");
export const fetchSellerSettlements = () => authed<{ summary: any; settlements: any[] }>("/seller/settlements");
export const fetchSellerAnalytics = () => authed<any>("/seller/analytics");
export const rupees = (p: number | null | undefined) =>
  p == null ? "—" : `₹${Math.floor(p / 100).toLocaleString("en-IN")}${p % 100 ? `.${String(p % 100).padStart(2, "0")}` : ""}`;
