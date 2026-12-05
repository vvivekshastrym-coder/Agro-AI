import React, { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { supabase } from "../lib/supabaseClient";
import {
  signInWithPhone,
  verifyPhoneOtp,
  signInWithEmail,
  verifyEmailOtp,
  signInAsGuestFarmer,
  fetchOtpPublicConfig,
  normalizeNationalPhone,
  maskPhone,
  maskEmail,
  checkUserOnboardingStatus,
  formatOAuthError,
  type Msg91WidgetConfig,
} from "../lib/useAuth";
import {
  isNativeCapacitorRuntime,
  runMsg91WidgetVerification,
} from "../lib/msg91Widget";
import { getDictionary, SUPPORTED_LANGUAGES, type LanguageCode } from "../lib/i18n";
import { useApp } from "../lib/AppContext";
import { AgroLogo } from "../components/AgroLogo";

export default function Login() {
  const navigate = useNavigate();
  const { language, setLanguage } = useApp();
  const [langCode, setLangCode] = useState<LanguageCode>(() => {
    if (language?.toLowerCase().startsWith("kn")) return "kn";
    if (language?.toLowerCase().startsWith("hi")) return "hi";
    if (language?.toLowerCase().startsWith("te")) return "te";
    if (language?.toLowerCase().startsWith("ta")) return "ta";
    return "en";
  });

  const t = getDictionary(langCode);
  const isKn = langCode === "kn";

  // Role intent only (server decides actual roles)
  const [roleIntent, setRoleIntent] = useState<"farmer" | "driver">("farmer");
  // Always-visible segmented verification tabs: default = mobile
  const [methodTab, setMethodTab] = useState<"mobile" | "email">("mobile");
  // Active step: "entry" | "otp"
  const [step, setStep] = useState<"entry" | "otp">("entry");
  const [otpChannel, setOtpChannel] = useState<"mobile" | "email">("mobile");

  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [maskedTarget, setMaskedTarget] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestEmailSwitch, setSuggestEmailSwitch] = useState(false);
  const [smsDegraded, setSmsDegraded] = useState(false);
  const [supportEmail, setSupportEmail] = useState("agroai2050@gmail.com");
  const [widgetConfig, setWidgetConfig] = useState<Msg91WidgetConfig | null>(null);

  const [otpDigits, setOtpDigits] = useState<string[]>(["", "", "", "", "", ""]);
  const inputRefs = useRef<(HTMLInputElement | null)[]>([]);
  const [resendTimer, setResendTimer] = useState(60);

  useEffect(() => {
    fetchOtpPublicConfig().then((cfg) => {
      if (!cfg) return;
      setSmsDegraded(Boolean(cfg.sms_degraded));
      if (cfg.support_email) setSupportEmail(cfg.support_email);
      setWidgetConfig(cfg.widget ?? null);
    });
  }, []);

  useEffect(() => {
    if (step !== "otp" || resendTimer <= 0) return;
    const interval = setInterval(() => {
      setResendTimer((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(interval);
  }, [step, resendTimer]);

  const handleLanguageChange = (code: string) => {
    setLangCode(code as LanguageCode);
    const langObj = SUPPORTED_LANGUAGES.find(
      (l: { code: string; label: string; native: string }) => l.code === code,
    );
    if (langObj) {
      setLanguage(langObj.label.split(" ")[0]);
    }
  };

  const handlePhoneChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const raw = e.target.value;
    // Strip accidental +91 or leading 0 when pasting full numbers while typing comfortably
    const digits = raw.replace(/\D/g, "");
    if (digits.length === 12 && digits.startsWith("91")) {
      setPhone(digits.slice(2));
    } else if (digits.length === 11 && digits.startsWith("0")) {
      setPhone(digits.slice(1));
    } else {
      setPhone(digits.slice(0, 10));
    }
    setError(null);
    setSuggestEmailSwitch(false);
  };

  async function completePostVerifyNavigation(userId: string, isNewUser?: boolean) {
    if (roleIntent === "driver") {
      window.location.assign("/logistics/register/driver");
      return;
    }
    const returnTo = sessionStorage.getItem("agro_return_to");
    if (!isNewUser) {
      const status = await checkUserOnboardingStatus(userId);
      if (status === "complete" || returnTo) {
        if (returnTo) sessionStorage.removeItem("agro_return_to");
        navigate(returnTo || "/", { replace: true });
        return;
      }
    }
    navigate("/onboarding", { replace: true });
  }

  async function handleSendMobileOtp(e?: React.FormEvent) {
    if (e) e.preventDefault();
    setError(null);
    setSuggestEmailSwitch(false);
    const clean10 = normalizeNationalPhone(phone);
    if (!clean10) {
      setError(
        isKn
          ? "6–9 ರಿಂದ ಪ್ರಾರಂಭವಾಗುವ ಮಾನ್ಯ 10-ಅಂಕಿಯ ಭಾರತೀಯ ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ನಮೂದಿಸಿ."
          : "Enter a valid 10-digit Indian mobile number starting with 6–9.",
      );
      return;
    }

    if (widgetConfig && !isNativeCapacitorRuntime()) {
      setLoading(true);
      const widgetRes = await runMsg91WidgetVerification(clean10, widgetConfig);
      if (widgetRes.otp) {
        const verifyRes = await verifyPhoneOtp(clean10, widgetRes.otp, { role: roleIntent });
        setLoading(false);
        if (verifyRes.error || !verifyRes.user) {
          setError(verifyRes.error || t.errGeneric);
          setSuggestEmailSwitch(true);
          return;
        }
        await completePostVerifyNavigation(verifyRes.user.id, verifyRes.isNewUser);
        return;
      }
      setLoading(false);
      setError(
        widgetRes.error ||
          "Verification was not completed. Please try again or verify with your email instead.",
      );
      setSuggestEmailSwitch(true);
      return;
    }

    setLoading(true);
    const res = await signInWithPhone(clean10, { role: roleIntent });
    setLoading(false);

    if (res.error) {
      setError(res.error);
      setSuggestEmailSwitch(Boolean(res.suggestEmailOtp));
      if (res.smsDegraded) setSmsDegraded(true);
      return;
    }

    setPhone(clean10);
    setOtpChannel("mobile");
    setMaskedTarget(res.phoneMasked || maskPhone(clean10));
    setStep("otp");
    setResendTimer(60);
    setOtpDigits(["", "", "", "", "", ""]);
    setTimeout(() => inputRefs.current[0]?.focus(), 120);
  }

  async function handleSendEmailOtp(e?: React.FormEvent) {
    if (e) e.preventDefault();
    setError(null);
    setSuggestEmailSwitch(false);
    const cleanEmail = email.trim().toLowerCase();
    if (!/^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,24}$/.test(cleanEmail)) {
      setError(isKn ? "ಮಾನ್ಯವಾದ ಇಮೇಲ್ ವಿಳಾಸವನ್ನು ನಮೂದಿಸಿ." : "Enter a valid email address.");
      return;
    }

    setLoading(true);
    try {
      const res = await signInWithEmail(cleanEmail, { role: roleIntent });
      setOtpChannel("email");
      setMaskedTarget(res.emailMasked || maskEmail(cleanEmail));
      setStep("otp");
      setResendTimer(res.cooldownSeconds || 60);
      setOtpDigits(["", "", "", "", "", ""]);
      setTimeout(() => inputRefs.current[0]?.focus(), 120);
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : "We couldn't send a verification email right now. Please try again.",
      );
    } finally {
      setLoading(false);
    }
  }

  const handleOtpChange = (index: number, val: string) => {
    setError(null);
    const digitsOnly = val.replace(/\D/g, "");
    if (!digitsOnly) {
      const next = [...otpDigits];
      next[index] = "";
      setOtpDigits(next);
      return;
    }
    const char = digitsOnly.slice(-1);
    const next = [...otpDigits];
    next[index] = char;
    setOtpDigits(next);

    if (index < 5 && char) {
      inputRefs.current[index + 1]?.focus();
    }
    const joined = next.join("");
    if (joined.length === 6) {
      submitOtpCode(joined);
    }
  };

  const handleOtpKeyDown = (index: number, e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Backspace" && !otpDigits[index] && index > 0) {
      inputRefs.current[index - 1]?.focus();
    }
  };

  const handleOtpPaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
    e.preventDefault();
    const pasted = e.clipboardData.getData("text").replace(/\D/g, "").slice(0, 6);
    if (!pasted) return;
    const next = ["", "", "", "", "", ""];
    for (let i = 0; i < pasted.length; i++) {
      next[i] = pasted[i];
    }
    setOtpDigits(next);
    if (pasted.length === 6) {
      submitOtpCode(pasted);
    } else {
      inputRefs.current[pasted.length]?.focus();
    }
  };

  async function submitOtpCode(code: string) {
    setError(null);
    setLoading(true);
    if (otpChannel === "email") {
      const { user, isNewUser, error: verifyErr } = await verifyEmailOtp(email, code, {
        role: roleIntent,
      });
      setLoading(false);
      if (verifyErr || !user) {
        setError(verifyErr || t.errGeneric);
        return;
      }
      await completePostVerifyNavigation(user.id, isNewUser);
      return;
    }

    const { user, isNewUser, error: verifyErr } = await verifyPhoneOtp(phone, code, {
      role: roleIntent,
    });
    setLoading(false);
    if (verifyErr || !user) {
      setError(verifyErr || t.errGeneric);
      return;
    }
    await completePostVerifyNavigation(user.id, isNewUser);
  }

  async function handleResendOtp() {
    if (resendTimer > 0 || loading) return;
    setError(null);
    setLoading(true);
    if (otpChannel === "email") {
      try {
        const res = await signInWithEmail(email, { role: roleIntent });
        setResendTimer(res.cooldownSeconds || 60);
        setOtpDigits(["", "", "", "", "", ""]);
        inputRefs.current[0]?.focus();
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Please wait 60 seconds before resending.");
        setResendTimer(60);
      } finally {
        setLoading(false);
      }
      return;
    }

    const res = await signInWithPhone(phone, { role: roleIntent });
    setLoading(false);
    if (res.error) {
      setError(res.error);
      setResendTimer(res.retryAfterSeconds || 60);
    } else {
      setResendTimer(60);
      setOtpDigits(["", "", "", "", "", ""]);
      inputRefs.current[0]?.focus();
    }
  }

  const handleGoogleSignIn = async () => {
    setError(null);
    setLoading(true);
    try {
      const redirectUrl = `${window.location.origin}/auth/callback`;
      const { error: oauthErr } = await supabase.auth.signInWithOAuth({
        provider: "google",
        options: {
          redirectTo: redirectUrl,
          queryParams: { prompt: "select_account" },
        },
      });
      if (oauthErr) throw oauthErr;
    } catch (err) {
      setError(formatOAuthError(err));
      setLoading(false);
    }
  };

  const handleGuestFarmer = async () => {
    if (roleIntent !== "farmer") return;
    setError(null);
    setLoading(true);
    const res = await signInAsGuestFarmer();
    setLoading(false);
    if (res.error) {
      setError(res.error);
      return;
    }
    navigate("/", { replace: true });
  };

  const isSellerReturn = (() => {
    try {
      return /mart\/seller/i.test(sessionStorage.getItem("agro_return_to") || "");
    } catch {
      return false;
    }
  })();

  return (
    <div className="min-h-screen w-full min-w-0 overflow-x-clip bg-cream lg:grid lg:grid-cols-[1.05fr_1fr]">
      <aside className="hidden flex-col justify-center bg-gradient-to-br from-forest to-forest-deep p-12 text-white xl:p-16 lg:flex">
        <div className="mx-auto w-full max-w-xl">
          <div className="mb-10 flex items-center gap-3 text-2xl font-bold">
            <AgroLogo className="h-10 w-10 rounded-full border border-white/30 object-cover" /> Agro AI
          </div>
          <h1 className="font-display text-4xl font-bold leading-tight xl:text-5xl">
            The AI team every farmer deserves.
          </h1>
          <p className="mt-5 max-w-lg text-lg text-white/80">
            Practical guidance for every season, in the language you speak.
          </p>
          <ul className="mt-10 space-y-4 text-base text-white/90">
            <li>✓ Crop health guidance from a leaf photo</li>
            <li>✓ Local weather and farming advisories</li>
            <li>✓ Market insights for your crops</li>
          </ul>
        </div>
      </aside>

      <section className="flex min-h-screen w-full min-w-0 flex-col justify-between px-4 py-5 sm:px-5 sm:py-6 font-sans lg:px-10 xl:px-16">
        {/* Top Header with Language Selector */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 shrink-0">
            <AgroLogo className="w-8 h-8 rounded-full border border-forest/20 object-cover shadow-sm" />
            <span className="font-display text-lg font-bold text-forest">Agro AI</span>
          </div>

          <div className="flex min-w-0 flex-1 justify-end gap-1 overflow-x-auto no-scrollbar lg:flex-none">
            {SUPPORTED_LANGUAGES.map((l: { code: string; label: string; native: string }) => (
              <button
                key={l.code}
                type="button"
                onClick={() => handleLanguageChange(l.code)}
                className={`text-xs px-2.5 py-1 rounded-full font-medium transition-colors shrink-0 ${
                  langCode === l.code
                    ? "bg-forest text-white"
                    : "bg-white text-ink-soft border border-line"
                }`}
              >
                {l.native}
              </button>
            ))}
          </div>
        </div>

        {/* Main Card */}
        <div className="my-auto w-full min-w-0 py-6 lg:mx-auto lg:max-w-[440px] lg:rounded-[28px] lg:border lg:border-line lg:bg-white lg:p-9 lg:shadow-soft">
          {step === "entry" && (
            <div>
              <div className="text-center mb-5">
                <div className="w-18 h-18 mx-auto mb-3 rounded-full bg-white border-2 border-forest flex items-center justify-center shadow-md overflow-hidden">
                  <AgroLogo className="w-full h-full object-cover" textClassName="text-sm font-bold text-forest" />
                </div>
                <h1 className="font-display text-2xl font-bold text-forest tracking-tight">
                  {roleIntent === "driver"
                    ? isKn
                      ? "ಆಗ್ರೋ AI ಚಾಲಕ ಪಾಲುದಾರರು"
                      : "Agro AI Driver Partners"
                    : "Agro AI"}
                </h1>
                <p className="text-ink-soft text-xs sm:text-sm mt-1.5 px-2 leading-relaxed font-medium">
                  {roleIntent === "driver"
                    ? isKn
                      ? "ನಿಮ್ಮ ವಾಹನ ನೋಂದಾಯಿಸಿ ಮತ್ತು ಪರಿಶೀಲನೆ ಪಡೆಯಿರಿ."
                      : "Register your vehicle and get verified by the Agro AI team."
                    : t.tagline}
                </p>
              </div>

              {/* Farmer / Driver Intent Toggle (never grants role server-side) */}
              <div
                role="radiogroup"
                aria-label={isKn ? "ನಾನು ಈ ರೂಪದಲ್ಲಿ ಲಾಗಿನ್ ಆಗುತ್ತಿದ್ದೇನೆ" : "I am signing in as"}
                className="grid grid-cols-2 gap-2 mb-4"
              >
                <button
                  type="button"
                  role="radio"
                  aria-checked={roleIntent === "farmer"}
                  onClick={() => {
                    setRoleIntent("farmer");
                    setError(null);
                  }}
                  className={`rounded-2xl py-2.5 px-2 text-xs sm:text-sm font-bold border transition-all ${
                    roleIntent === "farmer"
                      ? "border-forest bg-forest/10 text-forest"
                      : "border-line bg-white text-ink-soft"
                  }`}
                >
                  🌾 {isKn ? "ನಾನು ರೈತ" : "I'm a Farmer"}
                </button>
                <button
                  type="button"
                  role="radio"
                  aria-checked={roleIntent === "driver"}
                  onClick={() => {
                    setRoleIntent("driver");
                    setError(null);
                  }}
                  className={`rounded-2xl py-2.5 px-2 text-xs sm:text-sm font-bold border transition-all ${
                    roleIntent === "driver"
                      ? "border-saffron bg-saffron-pale text-[#7A400B]"
                      : "border-line bg-white text-ink-soft"
                  }`}
                >
                  🚚 {isKn ? "ನಾನು ಚಾಲಕ" : "I'm a Driver"}
                </button>
              </div>

              {/* Google Sign-In */}
              <button
                type="button"
                onClick={handleGoogleSignIn}
                disabled={loading}
                className="w-full flex items-center justify-center gap-3 rounded-full border border-line bg-white py-3 px-4 text-sm font-bold text-ink shadow-sm hover:bg-cream active:scale-[0.98] transition-all disabled:opacity-50"
              >
                <svg className="h-5 w-5 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                  <path fill="#4285F4" d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z" />
                  <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24Z" />
                  <path fill="#FBBC05" d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14Z" />
                  <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96Z" />
                </svg>
                <span>{isKn ? "Google ಮೂಲಕ ಮುಂದುವರಿಯಿರಿ" : "Continue with Google"}</span>
              </button>

              <div className="relative my-4 flex items-center">
                <div className="flex-grow border-t border-line" />
                <span className="mx-3 shrink-0 text-xs font-medium text-ink-soft">
                  {isKn ? "ಅಥವಾ OTP ಮೂಲಕ ಪರಿಶೀಲಿಸಿ" : "or continue with OTP"}
                </span>
                <div className="flex-grow border-t border-line" />
              </div>

              {/* SMS Degraded Proactive Banner */}
              {smsDegraded && methodTab === "mobile" && (
                <div
                  role="status"
                  aria-live="polite"
                  className="mb-3 rounded-2xl border border-saffron bg-cream p-3 text-xs text-[#6B3B0A] leading-relaxed"
                >
                  <div>
                    {isKn
                      ? "ಪ್ರಸ್ತುತ SMS ತಡವಾಗಬಹುದು. ತಕ್ಷಣ ಲಾಗಿನ್ ಆಗಲು ಇಮೇಲ್ (OTP) ಬಳಸಿ."
                      : "SMS delivery may be delayed right now. Verify with Email (OTP) for instant access."}
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setError(null);
                      setSuggestEmailSwitch(false);
                      setMethodTab("email");
                    }}
                    className="mt-2 rounded-full bg-saffron px-3 py-1 text-[11px] font-bold text-ink"
                  >
                    {isKn ? "ಇಮೇಲ್ ಮೂಲಕ ಪರಿಶೀಲಿಸಿ (OTP)" : "Verify with Email (OTP)"}
                  </button>
                </div>
              )}

              {/* Explicit Always-Visible Segmented Verification Tabs */}
              <div
                role="tablist"
                aria-label={isKn ? "ಪರಿಶೀಲನಾ ವಿಧಾನ" : "Verification method"}
                className="grid grid-cols-2 gap-1.5 rounded-2xl border border-line bg-[#F5EFE0] p-1 mb-4"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={methodTab === "mobile"}
                  onClick={() => {
                    setError(null);
                    setSuggestEmailSwitch(false);
                    setMethodTab("mobile");
                  }}
                  className={`rounded-xl py-2.5 px-2 text-[11.5px] sm:text-xs font-bold leading-tight transition-all ${
                    methodTab === "mobile"
                      ? "bg-forest text-cream shadow-sm"
                      : "text-ink-soft hover:text-ink"
                  }`}
                >
                  {isKn ? "ಮೊಬೈಲ್ ಮೂಲಕ ಪರಿಶೀಲಿಸಿ (OTP)" : "Verify with Mobile (OTP)"}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={methodTab === "email"}
                  onClick={() => {
                    setError(null);
                    setSuggestEmailSwitch(false);
                    setMethodTab("email");
                  }}
                  className={`rounded-xl py-2.5 px-2 text-[11.5px] sm:text-xs font-bold leading-tight transition-all ${
                    methodTab === "email"
                      ? "bg-forest text-cream shadow-sm"
                      : "text-ink-soft hover:text-ink"
                  }`}
                >
                  {isKn ? "ಇಮೇಲ್ ಮೂಲಕ ಪರಿಶೀಲಿಸಿ (OTP)" : "Verify with Email (OTP)"}
                </button>
              </div>

              {methodTab === "mobile" ? (
                <form onSubmit={handleSendMobileOtp} className="flex flex-col gap-3.5">
                  <div>
                    <label
                      htmlFor="login-phone-input"
                      className="block text-xs font-semibold text-ink-soft uppercase tracking-wider mb-1.5"
                    >
                      {t.phoneLabel}
                    </label>
                    <div className="flex items-center bg-white border border-line rounded-2xl px-4 py-3 shadow-sm focus-within:border-forest transition-colors">
                      <span className="font-bold text-forest text-base mr-3 select-none">+91</span>
                      <input
                        id="login-phone-input"
                        type="tel"
                        inputMode="numeric"
                        autoComplete="tel-national"
                        value={phone}
                        onChange={handlePhoneChange}
                        placeholder={t.phonePlaceholder}
                        className="w-full text-base font-semibold text-ink outline-none bg-transparent"
                      />
                    </div>
                  </div>

                  {error && (
                    <div
                      role="alert"
                      aria-live="assertive"
                      className="bg-red-50 border border-red-200 text-red-800 text-xs rounded-xl p-3 leading-relaxed"
                    >
                      <div>{error}</div>
                      {suggestEmailSwitch && (
                        <button
                          type="button"
                          onClick={() => {
                            setError(null);
                            setSuggestEmailSwitch(false);
                            setMethodTab("email");
                          }}
                          className="mt-2 rounded-full bg-forest px-3.5 py-1.5 text-xs font-bold text-cream"
                        >
                          {isKn ? "ಇಮೇಲ್ ಮೂಲಕ ಪರಿಶೀಲಿಸಿ" : "Verify with Email instead"}
                        </button>
                      )}
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={loading || phone.length < 10}
                    className="w-full bg-forest text-white rounded-full py-3.5 text-sm sm:text-base font-bold shadow-md hover:bg-forest-deep active:scale-[0.98] transition-all disabled:opacity-50"
                  >
                    {loading ? (isKn ? "ಕಳುಹಿಸಲಾಗುತ್ತಿದೆ..." : "Sending OTP...") : isKn ? "OTP ಕಳುಹಿಸಿ" : "Send OTP"}
                  </button>
                </form>
              ) : (
                <form onSubmit={handleSendEmailOtp} className="flex flex-col gap-3.5">
                  <div>
                    <label
                      htmlFor="login-email-input"
                      className="block text-xs font-semibold text-ink-soft uppercase tracking-wider mb-1.5"
                    >
                      {t.emailLabel}
                    </label>
                    <input
                      id="login-email-input"
                      type="email"
                      required
                      autoComplete="email"
                      placeholder={t.emailPlaceholder}
                      value={email}
                      onChange={(e) => {
                        setEmail(e.target.value);
                        setError(null);
                      }}
                      className="w-full border border-line rounded-2xl px-4 py-3.5 text-sm font-medium text-ink bg-white focus:border-forest focus:outline-none shadow-sm"
                    />
                  </div>

                  {error && (
                    <div
                      role="alert"
                      aria-live="assertive"
                      className="bg-red-50 border border-red-200 text-red-800 text-xs rounded-xl p-3 leading-relaxed"
                    >
                      <div>{error}</div>
                      <div className="mt-1.5">
                        {isKn ? "ಸಹಾಯ ಬೇಕೇ?" : "Need help?"}{" "}
                        <a href={`mailto:${supportEmail}`} className="font-bold underline">
                          {supportEmail}
                        </a>
                      </div>
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={loading || !email.trim()}
                    className="w-full bg-forest text-white rounded-full py-3.5 text-sm sm:text-base font-bold shadow-md hover:bg-forest-deep active:scale-[0.98] transition-all disabled:opacity-50"
                  >
                    {loading ? (isKn ? "ಕಳುಹಿಸಲಾಗುತ್ತಿದೆ..." : "Sending OTP...") : isKn ? "OTP ಕಳುಹಿಸಿ" : "Send OTP"}
                  </button>
                </form>
              )}

              {/* Guest option ONLY for Farmer role (never Driver or Seller flows) */}
              {roleIntent === "farmer" && !isSellerReturn && (
                <button
                  type="button"
                  onClick={handleGuestFarmer}
                  disabled={loading}
                  className="mt-3 w-full rounded-full border border-line bg-white py-3 px-4 text-xs sm:text-sm font-semibold text-forest hover:bg-cream transition-all"
                >
                  🌾 {isKn ? "ಅತಿಥಿ ರೈತರಾಗಿ ಮುಂದುವರಿಯಿರಿ" : "Explore as Guest Farmer"}
                </button>
              )}
            </div>
          )}

          {step === "otp" && (
            <div>
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  setStep("entry");
                }}
                className="text-xs font-bold text-forest hover:underline mb-4 inline-block"
              >
                {otpChannel === "email"
                  ? isKn
                    ? "← ಇಮೇಲ್ ಬದಲಾಯಿಸಿ"
                    : "← Change email"
                  : isKn
                    ? "← ಸಂಖ್ಯೆ ಬದಲಾಯಿಸಿ"
                    : "← Change number"}
              </button>

              <div className="text-center mb-5">
                <div className="w-14 h-14 mx-auto mb-3 rounded-full bg-forest/10 text-forest flex items-center justify-center text-2xl">
                  {otpChannel === "email" ? "✉️" : "📱"}
                </div>
                <h2 className="font-display text-xl sm:text-2xl font-bold text-forest leading-snug">
                  {otpChannel === "email"
                    ? isKn
                      ? "ನಿಮ್ಮ ಇಮೇಲ್ ಪರಿಶೀಲಿಸಿ - ಇಮೇಲ್‌ಗೆ ಕೋಡ್ ಕಳುಹಿಸಲಾಗಿದೆ"
                      : "Verify your email - code sent to your email"
                    : isKn
                      ? "ನಿಮ್ಮ ಸಂಖ್ಯೆ ಪರಿಶೀಲಿಸಿ - SMS ಮೂಲಕ ಕೋಡ್ ಕಳುಹಿಸಲಾಗಿದೆ"
                      : "Verify your number - code sent via SMS"}
                </h2>
                <div className="mt-2 inline-flex items-center gap-2 bg-white border border-line rounded-full px-3 py-1 text-xs">
                  <strong className="text-forest font-bold">{maskedTarget}</strong>
                </div>
              </div>

              <div className="flex justify-center gap-1.5 sm:gap-2.5 my-5">
                {otpDigits.map((digit, idx) => (
                  <input
                    key={idx}
                    ref={(el) => {
                      inputRefs.current[idx] = el;
                    }}
                    type="text"
                    inputMode="numeric"
                    autoComplete={idx === 0 ? "one-time-code" : "off"}
                    aria-label={`Digit ${idx + 1} of 6`}
                    maxLength={1}
                    value={digit}
                    onChange={(e) => handleOtpChange(idx, e.target.value)}
                    onKeyDown={(e) => handleOtpKeyDown(idx, e)}
                    onPaste={handleOtpPaste}
                    className="w-11 h-13 sm:w-12 sm:h-14 text-center text-xl sm:text-2xl font-bold rounded-2xl border-2 border-line bg-white focus:border-forest focus:outline-none shadow-sm transition-all"
                  />
                ))}
              </div>

              {error && (
                <div
                  role="alert"
                  aria-live="assertive"
                  className="bg-red-50 border border-red-200 text-red-800 text-xs rounded-xl p-3 leading-relaxed mb-4 text-center"
                >
                  {error}
                </div>
              )}

              <button
                type="button"
                onClick={() => submitOtpCode(otpDigits.join(""))}
                disabled={loading || otpDigits.join("").length !== 6}
                className="w-full bg-forest text-white rounded-full py-3.5 text-base font-bold shadow-md hover:bg-forest-deep active:scale-[0.98] transition-all disabled:opacity-50"
              >
                {loading ? t.verifyingBtn : t.verifyBtn}
              </button>

              {/* Server-Enforced 60-Second Resend Countdown */}
              <div className="text-center mt-5 text-xs text-ink-soft">
                {resendTimer > 0 ? (
                  <span>
                    {t.resendPrefix}{" "}
                    <strong className="text-forest font-bold">
                      {String(Math.floor(resendTimer / 60)).padStart(2, "0")}:
                      {String(resendTimer % 60).padStart(2, "0")}
                    </strong>
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={handleResendOtp}
                    disabled={loading}
                    className="text-forest font-bold underline hover:text-forest-deep"
                  >
                    {t.resendAction}
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Footer Terms & Privacy */}
        <div className="text-center text-[11px] text-ink-soft pt-4 border-t border-line/60">
          <p className="leading-relaxed">
            {t.termsNotice}{" "}
            <a href="/terms" target="_blank" rel="noopener noreferrer" className="underline text-forest font-semibold">
              {t.termsLink}
            </a>{" "}
            ·{" "}
            <a href="/privacy" target="_blank" rel="noopener noreferrer" className="underline text-forest font-semibold">
              {t.privacyLink}
            </a>
          </p>
        </div>
      </section>
    </div>
  );
}
