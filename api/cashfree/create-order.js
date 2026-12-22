/**
 * Agro AI — Cashfree Create Order Backend Endpoint (Node.js ESM Serverless Function)
 *
 * Route: POST /api/cashfree/create-order
 *
 * Required environment variables (NEVER hardcode or commit):
 *   - CASHFREE_APP_ID        Cashfree Client / App ID
 *   - CASHFREE_SECRET_KEY    Cashfree Secret Key
 *   - CASHFREE_ENV           "production" | "sandbox" (defaults to "sandbox")
 *   - CASHFREE_API_VERSION   Defaults to "2025-01-01"
 *
 * Security guarantees:
 *   - Credentials are read exclusively from process.env and never logged or returned.
 *   - Strict input validation and sanitization before calling Cashfree.
 *   - Strict upstream timeout (12s) and sanitized error responses (no raw upstream dumps).
 */

import crypto from "node:crypto";

const CASHFREE_BASES = {
  sandbox: "https://sandbox.cashfree.com/pg",
  production: "https://api.cashfree.com/pg",
};

const DEFAULT_API_VERSION = "2025-01-01";
const REQUEST_TIMEOUT_MS = 12_000;
const MAX_ORDER_AMOUNT = 10_000_000; // ₹1 crore safety cap

const PROD_ALLOWED_ORIGINS = new Set([
  "https://agroai.live",
  "https://www.agroai.live",
  "https://localhost",
  "capacitor://localhost",
  "ionic://localhost",
]);

function getCashfreeConfig() {
  const appId = (process.env.CASHFREE_APP_ID || "").trim();
  const secretKey = (process.env.CASHFREE_SECRET_KEY || "").trim();
  const rawEnv = (process.env.CASHFREE_ENV || "sandbox").trim().toLowerCase();
  const environment =
    rawEnv === "production" || rawEnv === "prod" || rawEnv === "live"
      ? "production"
      : "sandbox";
  const apiVersion = (process.env.CASHFREE_API_VERSION || DEFAULT_API_VERSION).trim();
  return { appId, secretKey, environment, apiVersion, baseUrl: CASHFREE_BASES[environment] };
}

function isOriginAllowed(origin, environment) {
  if (!origin) return false;
  if (PROD_ALLOWED_ORIGINS.has(origin)) return true;
  if (environment !== "production") {
    try {
      const u = new URL(origin);
      return u.hostname === "localhost" || u.hostname === "127.0.0.1";
    } catch {
      return false;
    }
  }
  return false;
}

function setSecurityHeaders(res, origin, environment) {
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  if (origin && isOriginAllowed(origin, environment)) {
    res.setHeader("Access-Control-Allow-Origin", origin);
    res.setHeader("Vary", "Origin");
    res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
    res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization");
  }
}

function sendJson(res, statusCode, payload) {
  res.statusCode = statusCode;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.end(JSON.stringify(payload));
}

function readJsonBody(req) {
  if (req.body && typeof req.body === "object" && !Buffer.isBuffer(req.body)) {
    return Promise.resolve(req.body);
  }
  if (typeof req.body === "string") {
    try {
      return Promise.resolve(JSON.parse(req.body));
    } catch {
      return Promise.reject(new Error("INVALID_JSON"));
    }
  }
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > 64 * 1024) {
        reject(new Error("PAYLOAD_TOO_LARGE"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      if (chunks.length === 0) return resolve({});
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")));
      } catch {
        reject(new Error("INVALID_JSON"));
      }
    });
    req.on("error", () => reject(new Error("INVALID_JSON")));
  });
}

function normalizePhone(raw) {
  const digits = String(raw || "").replace(/\D/g, "");
  if (digits.length === 12 && digits.startsWith("91")) {
    return digits.slice(2);
  }
  if (digits.length >= 10 && digits.length <= 15) {
    return digits;
  }
  return "";
}

function validateOrderInput(input, environment) {
  if (!input || typeof input !== "object") {
    return { error: "Request body must be a JSON object." };
  }

  const amountNum = Number(input.order_amount ?? input.amount);
  if (!Number.isFinite(amountNum) || amountNum < 1 || amountNum > MAX_ORDER_AMOUNT) {
    return { error: "order_amount must be a valid number between 1 and 10000000." };
  }
  const order_amount = Number(amountNum.toFixed(2));

  const order_currency = String(input.order_currency ?? input.currency ?? "INR")
    .trim()
    .toUpperCase();
  if (!/^[A-Z]{3}$/.test(order_currency)) {
    return { error: "order_currency must be a 3-letter ISO currency code (e.g. INR)." };
  }

  const customer =
    input.customer_details && typeof input.customer_details === "object"
      ? input.customer_details
      : {};
  const customer_id = String(customer.customer_id ?? input.customer_id ?? "")
    .trim()
    .replace(/[^a-zA-Z0-9_-]/g, "")
    .slice(0, 50);
  if (!customer_id) {
    return { error: "customer_details.customer_id is required." };
  }

  const customer_phone = normalizePhone(customer.customer_phone ?? input.customer_phone);
  if (!customer_phone) {
    return { error: "customer_details.customer_phone must be a valid 10-15 digit phone number." };
  }

  const customer_details = { customer_id, customer_phone };

  const rawEmail = String(customer.customer_email ?? input.customer_email ?? "").trim();
  if (rawEmail) {
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(rawEmail) || rawEmail.length > 100) {
      return { error: "customer_details.customer_email is invalid." };
    }
    customer_details.customer_email = rawEmail;
  }

  const rawName = String(customer.customer_name ?? input.customer_name ?? "").trim();
  if (rawName) {
    customer_details.customer_name = rawName.slice(0, 100);
  }

  let order_id = String(input.order_id || "").trim();
  if (order_id) {
    if (!/^[a-zA-Z0-9_-]{3,50}$/.test(order_id)) {
      return { error: "order_id must be 3-50 characters using letters, numbers, '_' or '-'." };
    }
  } else {
    order_id = `agro_${crypto.randomUUID().replace(/-/g, "").slice(0, 24)}`;
  }

  const payload = {
    order_id,
    order_amount,
    order_currency,
    customer_details,
  };

  if (input.order_note) {
    payload.order_note = String(input.order_note).trim().slice(0, 250);
  }

  const returnUrlRaw = String(input.order_meta?.return_url ?? input.return_url ?? "").trim();
  if (returnUrlRaw) {
    try {
      const parsed = new URL(returnUrlRaw);
      const isHttps = parsed.protocol === "https:";
      const isDevLocal =
        environment !== "production" &&
        parsed.protocol === "http:" &&
        (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1");
      if (!isHttps && !isDevLocal) {
        return { error: "order_meta.return_url must use https." };
      }
      payload.order_meta = { return_url: parsed.toString() };
    } catch {
      return { error: "order_meta.return_url must be a valid URL." };
    }
  }

  return { payload };
}

export async function createCashfreeOrder(orderPayload, config, fetchImpl = fetch) {
  const response = await fetchImpl(`${config.baseUrl}/orders`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "x-client-id": config.appId,
      "x-client-secret": config.secretKey,
      "x-api-version": config.apiVersion,
    },
    body: JSON.stringify(orderPayload),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const err = new Error("Cashfree API rejected order creation");
    err.httpStatus = response.status;
    err.code =
      response.status === 401 || response.status === 403
        ? "PAYMENT_PROVIDER_AUTH_ERROR"
        : response.status === 409
          ? "ORDER_ALREADY_EXISTS"
          : "PAYMENT_PROVIDER_ERROR";
    throw err;
  }

  if (!data || !data.order_id || !data.payment_session_id) {
    const err = new Error("Cashfree API returned an invalid order response");
    err.httpStatus = 502;
    err.code = "INVALID_PROVIDER_RESPONSE";
    throw err;
  }

  return {
    ok: true,
    order_id: data.order_id,
    cf_order_id: data.cf_order_id ?? null,
    order_amount: data.order_amount,
    order_currency: data.order_currency,
    order_status: data.order_status,
    payment_session_id: data.payment_session_id,
    environment: config.environment,
  };
}

export default async function handler(req, res) {
  const config = getCashfreeConfig();
  const origin = req.headers?.origin || "";
  setSecurityHeaders(res, origin, config.environment);

  if (req.method === "OPTIONS") {
    res.statusCode = 204;
    res.end();
    return;
  }

  if (req.method !== "POST") {
    res.setHeader("Allow", "POST, OPTIONS");
    sendJson(res, 405, {
      ok: false,
      error: { code: "METHOD_NOT_ALLOWED", message: "Only POST requests are allowed." },
    });
    return;
  }

  if (!config.appId || !config.secretKey) {
    sendJson(res, 503, {
      ok: false,
      error: {
        code: "PAYMENT_PROVIDER_NOT_CONFIGURED",
        message: "Payment checkout is temporarily unavailable.",
      },
    });
    return;
  }

  let body;
  try {
    body = await readJsonBody(req);
  } catch (err) {
    const isTooLarge = err.message === "PAYLOAD_TOO_LARGE";
    sendJson(res, isTooLarge ? 413 : 400, {
      ok: false,
      error: {
        code: isTooLarge ? "PAYLOAD_TOO_LARGE" : "INVALID_JSON",
        message: isTooLarge ? "Request body is too large." : "Invalid JSON request body.",
      },
    });
    return;
  }

  const { payload, error: validationError } = validateOrderInput(body, config.environment);
  if (validationError) {
    sendJson(res, 400, {
      ok: false,
      error: { code: "INVALID_ORDER", message: validationError },
    });
    return;
  }

  try {
    const order = await createCashfreeOrder(payload, config);
    sendJson(res, 200, order);
  } catch (err) {
    if (err?.name === "TimeoutError" || err?.name === "AbortError") {
      console.error("Cashfree create-order timeout");
      sendJson(res, 504, {
        ok: false,
        error: {
          code: "PAYMENT_PROVIDER_TIMEOUT",
          message: "Payment provider timed out. Please try again.",
        },
      });
      return;
    }

    const code = err?.code || "INTERNAL_SERVER_ERROR";
    const status =
      code === "ORDER_ALREADY_EXISTS"
        ? 409
        : code === "PAYMENT_PROVIDER_AUTH_ERROR" ||
            code === "PAYMENT_PROVIDER_ERROR" ||
            code === "INVALID_PROVIDER_RESPONSE"
          ? 502
          : 500;

    console.error("Cashfree create-order failed:", code, err?.httpStatus || "");
    sendJson(res, status, {
      ok: false,
      error: {
        code,
        message:
          code === "ORDER_ALREADY_EXISTS"
            ? "An order with this order_id already exists."
            : "Payment order could not be created right now. Please try again.",
      },
    });
  }
}
