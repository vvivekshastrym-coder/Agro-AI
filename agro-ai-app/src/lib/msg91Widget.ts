import { apiUrl } from "./api";
import type { Msg91WidgetConfig } from "./useAuth";

interface Msg91InitConfiguration {
  widgetId: string;
  tokenAuth: string;
  identifier?: string;
  exposeMethods?: boolean | string;
  success: (data: unknown) => void;
  failure: (error: unknown) => void;
}

declare global {
  interface Window {
    initSendOTP?: (config: Msg91InitConfiguration) => void;
    Capacitor?: {
      isNativePlatform?: () => boolean;
    };
  }
}

const WIDGET_SOURCES = [
  "https://verify.msg91.com/otp-provider.js",
  "https://verify.phone91.com/otp-provider.js",
];

let scriptLoadPromise: Promise<void> | null = null;

export function isNativeCapacitorRuntime(): boolean {
  try {
    return Boolean(window.Capacitor?.isNativePlatform?.());
  } catch {
    return false;
  }
}

function loadMsg91WidgetScript(): Promise<void> {
  if (typeof window.initSendOTP === "function") {
    return Promise.resolve();
  }
  if (scriptLoadPromise) {
    return scriptLoadPromise;
  }

  scriptLoadPromise = new Promise<void>((resolve, reject) => {
    const attempt = (idx: number) => {
      if (idx >= WIDGET_SOURCES.length) {
        scriptLoadPromise = null;
        reject(new Error("Could not load verification widget."));
        return;
      }
      const script = document.createElement("script");
      script.src = WIDGET_SOURCES[idx];
      script.async = true;
      script.onload = () => {
        if (typeof window.initSendOTP === "function") {
          resolve();
        } else {
          attempt(idx + 1);
        }
      };
      script.onerror = () => {
        attempt(idx + 1);
      };
      document.head.appendChild(script);
    };

    attempt(0);
  });

  return scriptLoadPromise;
}

function extractWidgetToken(data: unknown): string {
  if (typeof data === "string") {
    return data.trim();
  }
  if (data && typeof data === "object") {
    const rec = data as Record<string, unknown>;
    const candidate =
      rec.message ?? rec["access-token"] ?? rec.accessToken ?? rec.token;
    if (typeof candidate === "string") {
      return candidate.trim();
    }
  }
  return "";
}

async function exchangeWidgetAccessToken(
  nationalPhone: string,
  accessToken: string,
): Promise<{ otp?: string; error?: string }> {
  try {
    const res = await fetch(apiUrl("/api/auth/phone-otp/widget-exchange"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        phone: `+91${nationalPhone}`,
        access_token: accessToken,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data?.otp) {
      const msg =
        data?.detail?.error?.message ||
        "Verification was not completed. Please try again or verify with your email instead.";
      return { error: msg };
    }
    return { otp: String(data.otp) };
  } catch {
    return {
      error:
        "Network error during mobile verification. Please try again or verify with your email instead.",
    };
  }
}

export async function runMsg91WidgetVerification(
  nationalPhone: string,
  widget: Msg91WidgetConfig,
): Promise<{ otp?: string; error?: string }> {
  if (!/^[6-9]\d{9}$/.test(nationalPhone)) {
    return { error: "Enter a valid 10-digit Indian mobile number starting with 6–9." };
  }

  try {
    await loadMsg91WidgetScript();
  } catch {
    return {
      error:
        "Could not open mobile verification right now. Please verify with your email instead.",
    };
  }

  return new Promise((resolve) => {
    let settled = false;
    const finish = (result: { otp?: string; error?: string }) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };

    try {
      window.initSendOTP?.({
        widgetId: widget.widget_id,
        tokenAuth: widget.token_auth,
        identifier: `91${nationalPhone}`,
        success: (data: unknown) => {
          const token = extractWidgetToken(data);
          if (!token) {
            finish({
              error:
                "Verification was not completed. Please try again or verify with your email instead.",
            });
            return;
          }
          exchangeWidgetAccessToken(nationalPhone, token).then(finish);
        },
        failure: () => {
          finish({
            error:
              "Verification was not completed. Please try again or verify with your email instead.",
          });
        },
      });
    } catch {
      finish({
        error:
          "Verification was not completed. Please try again or verify with your email instead.",
      });
    }
  });
}
