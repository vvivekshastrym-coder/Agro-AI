/**
 * Agro AI Firebase Client Integration
 * Project: gen-lang-client-0224945015 (AGRO AI)
 * 
 * Provides Firebase App, Firebase Authentication (Phone OTP & Google Auth),
 * and Firestore integration for Agro AI.
 */

// Production Firebase Configuration
export const firebaseConfig = {
  apiKey: "AIzaSyC-Dj9TJoFMZeCfYTrC77mFwQchgjDhPYs",
  authDomain: "gen-lang-client-0224945015.firebaseapp.com",
  projectId: "gen-lang-client-0224945015",
  storageBucket: "gen-lang-client-0224945015.firebasestorage.app",
  messagingSenderId: "390368260977",
  appId: "1:390368260977:web:d3076ca38d0e18fd1dbcd0",
  measurementId: "G-CBLVGBDRWR"
};

let _firebaseApp = null;
let _firebaseAuth = null;
let _recaptchaVerifier = null;
let _recaptchaWidgetId = null;
let _confirmationResult = null;

/**
 * Initializes Firebase App instance
 */
export async function getFirebaseApp() {
  if (_firebaseApp) return _firebaseApp;
  try {
    const { initializeApp, getApps } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-app.js");
    const apps = getApps();
    if (apps.length > 0) {
      _firebaseApp = apps[0];
    } else {
      _firebaseApp = initializeApp(firebaseConfig);
    }
    return _firebaseApp;
  } catch (err) {
    console.warn("Firebase SDK initialization error:", err);
    return null;
  }
}

/**
 * Gets Firebase Auth instance with language localization
 */
export async function getFirebaseAuth() {
  if (_firebaseAuth) return _firebaseAuth;
  const app = await getFirebaseApp();
  if (!app) return null;
  try {
    const { getAuth } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-auth.js");
    _firebaseAuth = getAuth(app);
    // Localize reCAPTCHA widget and SMS to user's preferred language (Kannada, Hindi, English)
    try {
      const preferredLang = (typeof window !== "undefined" && (window.currentLang || localStorage.getItem('kisanLang'))) || 'en';
      _firebaseAuth.languageCode = preferredLang;
    } catch (_) {}
    return _firebaseAuth;
  } catch (err) {
    console.warn("Firebase Auth load error:", err);
    return null;
  }
}

/**
 * Resets the reCAPTCHA widget when a verification error occurs
 */
export function resetRecaptcha() {
  try {
    if (typeof window !== "undefined" && window.grecaptcha && _recaptchaWidgetId !== null) {
      window.grecaptcha.reset(_recaptchaWidgetId);
    } else if (_recaptchaVerifier) {
      _recaptchaVerifier.render().then(wId => {
        if (typeof window !== "undefined" && window.grecaptcha) {
          window.grecaptcha.reset(wId);
        }
      }).catch(() => {});
    }
  } catch (err) {
    console.warn("reCAPTCHA reset warning:", err);
  }
}

/**
 * Toggles app verification for integration testing with fictional numbers
 * (e.g. +91 98765 43210 with code 123456 without consuming SMS quota)
 */
export async function setAppVerificationDisabledForTesting(disabled = true) {
  const auth = await getFirebaseAuth();
  if (auth && auth.settings) {
    auth.settings.appVerificationDisabledForTesting = !!disabled;
  }
}

/**
 * Prepares and renders the Firebase reCAPTCHA verifier for Phone OTP
 * Supports both invisible reCAPTCHA and visible container widgets.
 *
 * @param {string} containerId - DOM ID of container element (default: 'recaptcha-container')
 * @param {Object} options - { size: 'invisible'|'normal', callback, 'expired-callback' }
 */
export async function setupRecaptcha(containerId = "recaptcha-container", options = {}) {
  const auth = await getFirebaseAuth();
  if (!auth) return null;
  const { RecaptchaVerifier } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-auth.js");

  // Ensure target container element exists in DOM
  if (typeof document !== "undefined") {
    let el = document.getElementById(containerId);
    if (!el) {
      el = document.createElement("div");
      el.id = containerId;
      document.body.appendChild(el);
    }
  }

  // Clear any existing verifier instance before creating a new one
  if (_recaptchaVerifier) {
    try { _recaptchaVerifier.clear(); } catch (_) {}
    _recaptchaVerifier = null;
    _recaptchaWidgetId = null;
  }

  const verifierOptions = {
    size: options.size || "invisible",
    callback: (response) => {
      if (typeof options.callback === "function") options.callback(response);
    },
    "expired-callback": () => {
      console.warn("reCAPTCHA response expired. Resetting...");
      resetRecaptcha();
      if (typeof options["expired-callback"] === "function") options["expired-callback"]();
    }
  };

  _recaptchaVerifier = new RecaptchaVerifier(auth, containerId, verifierOptions);

  try {
    const widgetId = await _recaptchaVerifier.render();
    _recaptchaWidgetId = widgetId;
    if (typeof window !== "undefined") {
      window.recaptchaWidgetId = widgetId;
      window.recaptchaVerifier = _recaptchaVerifier;
    }
  } catch (renderErr) {
    console.warn("reCAPTCHA render warning:", renderErr);
  }

  return _recaptchaVerifier;
}

/**
 * Sends real SMS OTP via Firebase Authentication using the reCAPTCHA verifier
 *
 * @param {string} phoneNumber - Indian or international mobile number
 * @param {string} containerId - Target container ID (default: 'recaptcha-container')
 * @param {Object} options - Optional reCAPTCHA parameters
 */
export async function sendFirebasePhoneOtp(phoneNumber, containerId = "recaptcha-container", options = {}) {
  const auth = await getFirebaseAuth();
  if (!auth) throw new Error("Firebase Auth is not initialized.");
  const { signInWithPhoneNumber } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-auth.js");

  const verifier = await setupRecaptcha(containerId, options);
  const clean = phoneNumber.replace(/\D/g, "");
  const formattedPhone = phoneNumber.startsWith("+")
    ? phoneNumber
    : (clean.length === 10 ? `+91${clean}` : `+${clean}`);

  try {
    _confirmationResult = await signInWithPhoneNumber(auth, formattedPhone, verifier);
    if (typeof window !== "undefined") {
      window.confirmationResult = _confirmationResult;
    }
    return {
      success: true,
      confirmationResult: _confirmationResult,
      phone: formattedPhone,
      message: `OTP sent successfully via Firebase to ${formattedPhone}`
    };
  } catch (err) {
    // Reset reCAPTCHA on failure so user can immediately retry
    resetRecaptcha();

    let userMessage = err.message || "Failed to send OTP.";
    if (err.code === "auth/invalid-phone-number") {
      userMessage = "Invalid phone number format. Please enter a valid 10-digit mobile number.";
    } else if (err.code === "auth/too-many-requests") {
      userMessage = "Too many attempts. Please wait a few minutes before requesting another OTP.";
    } else if (err.code === "auth/quota-exceeded") {
      userMessage = "SMS verification quota temporarily exceeded. Please try again later or continue as Guest Farmer.";
    } else if (err.code === "auth/captcha-check-failed") {
      userMessage = "reCAPTCHA verification failed. Please refresh and try again.";
    } else if (err.code === "auth/unauthorized-domain") {
      userMessage = "This domain is not authorized in Firebase Console for phone authentication.";
    }

    const enhancedErr = new Error(userMessage);
    enhancedErr.code = err.code;
    enhancedErr.originalError = err;
    throw enhancedErr;
  }
}

/**
 * Verifies the 6-digit OTP code with Firebase and establishes the authenticated session
 */
export async function verifyFirebasePhoneOtp(code) {
  if (!_confirmationResult && typeof window !== "undefined" && window.confirmationResult) {
    _confirmationResult = window.confirmationResult;
  }
  if (!_confirmationResult) {
    throw new Error("No pending OTP request found. Please request a verification code first.");
  }

  const cleanCode = String(code).trim().replace(/\D/g, "");
  const result = await _confirmationResult.confirm(cleanCode);
  const session = await handleAuthSuccess(result.user);
  return { user: result.user, session };
}

export function getConfirmationResult() {
  return _confirmationResult;
}

async function handleAuthSuccess(user) {
  if (!user) return null;
  const idToken = await user.getIdToken();
  
  const googleSession = {
    access_token: idToken,
    token_type: "bearer",
    user: {
      id: user.uid,
      email: user.email,
      phone: user.phoneNumber || null,
      user_metadata: {
        full_name: user.displayName || (user.email ? user.email.split("@")[0] : "Farmer"),
        name: user.displayName,
        avatar_url: user.photoURL || "",
      },
      app_metadata: {
        provider: "google",
      },
    },
  };

  localStorage.setItem("kisanAuth", "true");
  localStorage.setItem("kisanUser", JSON.stringify({
    id: user.uid,
    email: user.email,
    name: user.displayName || "Farmer Partner",
    avatar: user.photoURL || ""
  }));

  window.dispatchEvent(new CustomEvent("agro:signed-in", { detail: googleSession }));
  return googleSession;
}

/**
 * Sign in using Google Authentication via Firebase Auth
 */
export async function signInWithGoogleFirebase() {
  const auth = await getFirebaseAuth();
  if (!auth) throw new Error("Firebase Auth is not initialized.");
  const { GoogleAuthProvider, signInWithPopup, signInWithRedirect } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-auth.js");
  const provider = new GoogleAuthProvider();
  provider.addScope("email");
  provider.addScope("profile");
  provider.setCustomParameters({ prompt: "select_account" });
  
  let result = null;
  try {
    result = await signInWithPopup(auth, provider);
  } catch (popupErr) {
    if (popupErr.code === "auth/popup-blocked") {
      console.warn("Popup blocked by browser; initiating redirect sign-in flow...");
      await signInWithRedirect(auth, provider);
      return { redirect: true };
    }
    throw popupErr;
  }

  if (!result || !result.user) return null;
  return await handleAuthSuccess(result.user);
}

/**
 * Check and resolve any pending redirect sign-in results (e.g., mobile or popup fallback)
 */
export async function checkRedirectResult() {
  try {
    const auth = await getFirebaseAuth();
    if (!auth) return null;
    const { getRedirectResult } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-auth.js");
    const result = await getRedirectResult(auth);
    if (result && result.user) {
      return await handleAuthSuccess(result.user);
    }
  } catch (err) {
    console.warn("Firebase redirect auth check notice:", err);
  }
  return null;
}

/**
 * Set up real-time Firebase Auth state change observer
 */
export async function initAuthListener(callback) {
  try {
    const auth = await getFirebaseAuth();
    if (!auth) return () => {};
    const { onAuthStateChanged } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-auth.js");
    return onAuthStateChanged(auth, async (user) => {
      if (user) {
        const idToken = await user.getIdToken().catch(() => null);
        if (callback) callback({ user, idToken });
      } else {
        if (callback) callback(null);
      }
    });
  } catch (err) {
    console.warn("Firebase auth listener setup notice:", err);
    return () => {};
  }
}

/**
 * Sign out from Firebase Auth
 */
export async function signOutFirebase() {
  try {
    const auth = await getFirebaseAuth();
    if (!auth) return;
    const { signOut } = await import("https://www.gstatic.com/firebasejs/10.12.0/firebase-auth.js");
    await signOut(auth);
  } catch (err) {
    console.warn("Firebase sign out error:", err);
  }
}

// Global window registration for non-module script access
if (typeof window !== "undefined") {
  window.AgroFirebase = {
    firebaseConfig,
    getFirebaseApp,
    getFirebaseAuth,
    setupRecaptcha,
    resetRecaptcha,
    sendFirebasePhoneOtp,
    verifyFirebasePhoneOtp,
    setAppVerificationDisabledForTesting,
    getConfirmationResult,
    signInWithGoogleFirebase,
    checkRedirectResult,
    initAuthListener,
    signOutFirebase
  };
}

