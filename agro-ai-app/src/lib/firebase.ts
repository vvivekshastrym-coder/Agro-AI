/**
 * Agro AI Firebase Client (React / TypeScript)
 * Project: gen-lang-client-0224945015 (AGRO AI)
 */

import { initializeApp, getApps, getApp, FirebaseApp } from "firebase/app";
import { getAuth, Auth, RecaptchaVerifier, signInWithPhoneNumber, ConfirmationResult } from "firebase/auth";

export const firebaseConfig = {
  apiKey: "AIzaSyC-Dj9TJoFMZeCfYTrC77mFwQchgjDhPYs",
  authDomain: "gen-lang-client-0224945015.firebaseapp.com",
  projectId: "gen-lang-client-0224945015",
  storageBucket: "gen-lang-client-0224945015.firebasestorage.app",
  messagingSenderId: "390368260977",
  appId: "1:390368260977:web:d3076ca38d0e18fd1dbcd0",
  measurementId: "G-CBLVGBDRWR"
};

export const app: FirebaseApp = getApps().length > 0 ? getApp() : initializeApp(firebaseConfig);
export const auth: Auth = getAuth(app);

let confirmationResult: ConfirmationResult | null = null;
let recaptchaVerifier: RecaptchaVerifier | null = null;
let recaptchaWidgetId: number | null = null;

export function setupRecaptcha(
  containerId = "recaptcha-container",
  options?: { size?: "invisible" | "normal"; callback?: () => void; "expired-callback"?: () => void }
): RecaptchaVerifier {
  if (typeof document !== "undefined") {
    let el = document.getElementById(containerId);
    if (!el) {
      el = document.createElement("div");
      el.id = containerId;
      document.body.appendChild(el);
    }
  }

  if (recaptchaVerifier) {
    try {
      recaptchaVerifier.clear();
    } catch (_) {}
    recaptchaVerifier = null;
    recaptchaWidgetId = null;
  }

  recaptchaVerifier = new RecaptchaVerifier(auth, containerId, {
    size: options?.size || "invisible",
    callback: () => {
      if (options?.callback) options.callback();
    },
    "expired-callback": () => {
      resetRecaptcha();
      if (options?.["expired-callback"]) options["expired-callback"]();
    }
  });

  recaptchaVerifier.render().then((wId) => {
    recaptchaWidgetId = wId;
    if (typeof window !== "undefined") {
      (window as any).recaptchaWidgetId = wId;
      (window as any).recaptchaVerifier = recaptchaVerifier;
    }
  }).catch((err) => {
    console.warn("reCAPTCHA render error:", err);
  });

  return recaptchaVerifier;
}

export function resetRecaptcha(): void {
  try {
    if (typeof window !== "undefined" && (window as any).grecaptcha && recaptchaWidgetId !== null) {
      (window as any).grecaptcha.reset(recaptchaWidgetId);
    } else if (recaptchaVerifier) {
      recaptchaVerifier.render().then((wId) => {
        if (typeof window !== "undefined" && (window as any).grecaptcha) {
          (window as any).grecaptcha.reset(wId);
        }
      }).catch(() => {});
    }
  } catch (err) {
    console.warn("reCAPTCHA reset warning:", err);
  }
}

export function setAppVerificationDisabledForTesting(disabled = true): void {
  if (auth && (auth as any).settings) {
    (auth as any).settings.appVerificationDisabledForTesting = !!disabled;
  }
}

export async function sendFirebasePhoneOtp(
  phone: string,
  appVerifier?: RecaptchaVerifier,
  containerId = "recaptcha-container"
): Promise<ConfirmationResult> {
  const verifier = appVerifier || setupRecaptcha(containerId);
  const clean = phone.replace(/\D/g, "");
  const formatted = phone.startsWith("+")
    ? phone
    : (clean.length === 10 ? `+91${clean}` : `+${clean}`);
  try {
    confirmationResult = await signInWithPhoneNumber(auth, formatted, verifier);
    if (typeof window !== "undefined") {
      (window as any).confirmationResult = confirmationResult;
    }
    return confirmationResult;
  } catch (err) {
    resetRecaptcha();
    throw err;
  }
}

export async function verifyFirebasePhoneOtp(code: string) {
  if (!confirmationResult && typeof window !== "undefined" && (window as any).confirmationResult) {
    confirmationResult = (window as any).confirmationResult;
  }
  if (!confirmationResult) throw new Error("No active OTP verification session found.");
  const clean = code.trim().replace(/\D/g, "");
  const res = await confirmationResult.confirm(clean);
  return res.user;
}

export function getConfirmationResult(): ConfirmationResult | null {
  return confirmationResult;
}
