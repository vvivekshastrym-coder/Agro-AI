import { tr } from "../lib/tr";
import { Icon, type IconName } from "../components/Icon";
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  useAuth,
  signOut,
  signInWithPhone,
  verifyPhoneOtp,
  signInWithEmail,
  verifyEmailOtp,
  fetchOtpPublicConfig,
  normalizeNationalPhone,
  type Msg91WidgetConfig,
} from "../lib/useAuth";
import {
  isNativeCapacitorRuntime,
  runMsg91WidgetVerification,
} from "../lib/msg91Widget";
import { useApp } from "../lib/AppContext";
import { getDictionary } from "../lib/i18n";
import { AccountPrivacy } from "../components/AccountPrivacy";
import {
  FarmerProfile as ProfileType,
  Farm,
  FarmCrop,
  SUPPORTED_LANGUAGES,
  KARNATAKA_LOCATION_DATA,
  COMMON_CROPS,
  FARMING_TYPES,
  IRRIGATION_SOURCES,
  LAND_OWNERSHIP_OPTIONS,
  calculateProfileCompletion,
  getFarmerProfile,
  getFarmerFarms,
  getFarmCrops,
  saveFarmerProfile,
  saveFarmsAndCrops
} from "../lib/farmerProfile";

const APP_LANGUAGES = [["en", "English"], ["kn", "ಕನ್ನಡ"], ["hi", "हिंदी"], ["te", "తెలుగు"], ["ta", "தமிழ்"]];

export default function FarmerProfile() {
  const { user, isPhoneVerified, isEmailVerified, accountSecurity, refreshAccountSecurity } = useAuth();
  const [linkMode, setLinkMode] = useState<"mobile" | "email" | null>(null);
  const [linkInput, setLinkInput] = useState("");
  const [linkCodeSent, setLinkCodeSent] = useState(false);
  const [linkCode, setLinkCode] = useState("");
  const [linkBusy, setLinkBusy] = useState(false);
  const [linkNotice, setLinkNotice] = useState<string | null>(null);
  const [linkError, setLinkError] = useState<string | null>(null);
  const [widgetConfig, setWidgetConfig] = useState<Msg91WidgetConfig | null>(null);

  useEffect(() => {
    fetchOtpPublicConfig().then((cfg) => {
      if (cfg) setWidgetConfig(cfg.widget ?? null);
    });
  }, []);
  const navigate = useNavigate();
  const { language, setLanguage, setLocation, refreshProfile } = useApp();

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Form State
  const [fullName, setFullName] = useState("");
  const [prefLang, setPrefLang] = useState(language || "kn");
  const [stateName, setStateName] = useState("Karnataka");
  const [district, setDistrict] = useState("Mandya");
  const [taluk, setTaluk] = useState("");
  const [village, setVillage] = useState("");
  const [onboardingStatus, setOnboardingStatus] = useState<"draft" | "complete">("draft");
  const [notifications, setNotifications] = useState({
    sms: true,
    whatsapp: true,
    weather_alerts: true
  });

  const [farms, setFarms] = useState<Farm[]>([]);
  const [cropsByFarm, setCropsByFarm] = useState<Record<number, FarmCrop[]>>({});
  const [selectedFarmIdx, setSelectedFarmIdx] = useState(0);
  const [newCropName, setNewCropName] = useState("");

  const t = getDictionary(prefLang);

  useEffect(() => {
    async function loadData() {
      if (!user) return;
      setLoading(true);
      try {
        const [profile, loadedFarms] = await Promise.all([
          getFarmerProfile(user.id),
          getFarmerFarms(user.id)
        ]);

        if (profile) {
          setFullName(profile.full_name || "");
          if (profile.language) {
            setPrefLang(profile.language);
            setLanguage(profile.language);
          }
          setStateName(profile.state || "Karnataka");
          setDistrict(profile.district || "Mandya");
          setTaluk(profile.taluk || "");
          setVillage(profile.village || "");
          setOnboardingStatus(profile.onboarding_status || "draft");
          if (profile.notification_preferences) {
            setNotifications(profile.notification_preferences);
          }
        }

        if (loadedFarms && loadedFarms.length > 0) {
          setFarms(loadedFarms);
          const farmIds = loadedFarms.map((f) => f.id).filter(Boolean) as string[];
          if (farmIds.length > 0) {
            const loadedCrops = await getFarmCrops(farmIds);
            const grouped: Record<number, FarmCrop[]> = {};
            loadedFarms.forEach((f, idx) => {
              grouped[idx] = loadedCrops.filter((c) => c.farm_id === f.id);
            });
            setCropsByFarm(grouped);
          }
        } else {
          // Default empty farm
          setFarms([
            {
              name: "Main Farm (ಮುಖ್ಯ ಹೊಲ)",
              farming_types: ["crop"],
              area_value: 3,
              area_unit: "acres",
              ownership: "own",
              irrigation: ["borewell"]
            }
          ]);
          setCropsByFarm({ 0: [] });
        }
      } catch (err: any) {
        console.error("Error loading farmer profile:", err);
        setErrorMessage(err.message || tr("Failed to load profile."));
      } finally {
        setLoading(false);
      }
    }
    loadData();
  }, [user, setLanguage]);

  const handleSaveChanges = async () => {
    if (!user) return;
    setSaving(true);
    setSaveSuccess(false);
    setErrorMessage(null);

    try {
      await saveFarmerProfile({
        user_id: user.id,
        full_name: fullName.trim(),
        language: prefLang,
        state: stateName.trim(),
        district: district.trim(),
        taluk: taluk.trim(),
        village: village.trim(),
        notification_preferences: notifications,
        onboarding_status: onboardingStatus
      });

      const savedFarms = await saveFarmsAndCrops(user.id, farms, cropsByFarm);
      if (savedFarms.length > 0) {
        setFarms(savedFarms);
      }

      setLanguage(prefLang);
      if (village && district) {
        setLocation(`${village.trim()}, ${district.trim()}`);
      }
      await refreshProfile();

      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err: any) {
      console.error("Save profile error:", err);
      setErrorMessage(err.message || tr("Failed to save profile changes."));
    } finally {
      setSaving(false);
    }
  };

  const [editing, setEditing] = useState(false);
  const { setLanguage: setAppLanguage, language: appLanguage } = useApp();

  const handleSignOut = async () => {
    await signOut();
    navigate("/login", { replace: true });
  };

  const updateFarm = (index: number, updates: Partial<Farm>) => {
    setFarms((prev) => {
      const copy = [...prev];
      copy[index] = { ...copy[index], ...updates };
      return copy;
    });
  };

  const addFarm = () => {
    const nextIdx = farms.length;
    setFarms((prev) => [
      ...prev,
      {
        name: `Farm ${nextIdx + 1}`,
        farming_types: ["crop"],
        area_value: "",
        area_unit: "acres",
        ownership: "own",
        irrigation: ["borewell"]
      }
    ]);
    setCropsByFarm((prev) => ({ ...prev, [nextIdx]: [] }));
    setSelectedFarmIdx(nextIdx);
  };

  const toggleCrop = (cropName: string) => {
    setCropsByFarm((prev) => {
      const list = prev[selectedFarmIdx] || [];
      const exists = list.some((c) => c.crop_name.toLowerCase() === cropName.toLowerCase());
      let updated: FarmCrop[];
      if (exists) {
        updated = list.filter((c) => c.crop_name.toLowerCase() !== cropName.toLowerCase());
      } else {
        updated = [...list, { crop_name: cropName, area_value: "", sown_on: "" }];
      }
      return { ...prev, [selectedFarmIdx]: updated };
    });
  };

  const addCustomCrop = () => {
    if (!newCropName.trim()) return;
    toggleCrop(newCropName.trim());
    setNewCropName("");
  };

  const completion = calculateProfileCompletion(
    {
      full_name: fullName,
      language: prefLang,
      state: stateName,
      district,
      village
    },
    farms
  );

  const availableTaluks = KARNATAKA_LOCATION_DATA[district] || [];
  const currentCrops = cropsByFarm[selectedFarmIdx] || [];
  const phone = user?.phone || "";
  const phoneVerified = Boolean(isPhoneVerified);

  if (loading) {
    return (
      <div className="min-h-screen bg-cream flex flex-col items-center justify-center p-6 text-center">
        <div className="w-10 h-10 border-4 border-forest border-t-transparent rounded-full animate-spin mb-4" />
        <p className="text-forest font-semibold">{tr("Loading profile…")}</p>
      </div>
    );
  }

  if (!editing) {
    const method = accountSecurity?.sign_in_method || (phoneVerified ? "Mobile OTP" : isEmailVerified ? "Email OTP" : "Signed in");
    const rows: { icon: IconName; label: string; sub: string }[] = [
      { icon: "user", label: "Profile", sub: "Name, village, land and crops" },
      { icon: "lock", label: "Login method", sub: method },
    ];
    return (
      <div className="mx-auto flex min-h-screen max-w-md flex-col gap-4 bg-cream p-4">
        <div className="flex items-center gap-3">
          <button onClick={() => navigate(-1)} aria-label={tr("Back")} className="flex h-11 w-11 items-center justify-center rounded-full border border-line bg-white">
            <Icon name="chevron" className="rotate-180" />
          </button>
          <h1 className="font-display text-lg font-bold">{tr("Account and security")}</h1>
        </div>

        <div className="flex items-center gap-3">
          <span className="flex h-16 w-16 items-center justify-center rounded-full bg-forest font-display text-2xl font-bold text-white">{(fullName || "F").charAt(0).toUpperCase()}</span>
          <span>
            <span className="block font-display text-xl font-bold">{fullName || tr("Farmer")}</span>
            <span className="text-xs text-ink-soft">{phone || [village, district].filter(Boolean).join(", ")}</span>
          </span>
        </div>

        <div className="card divide-y divide-line !py-1">
          {rows.map((row) => (
            <button key={row.label} onClick={() => setEditing(true)} className="flex min-h-[64px] w-full items-center gap-3 text-left">
              <Icon name={row.icon} />
              <span className="flex-1">
                <span className="block text-sm font-semibold">{tr(row.label)}</span>
                <span className="text-xs text-ink-soft">{tr(row.sub)}</span>
              </span>
              <Icon name="chevron" size={18} className="text-ink-soft" />
            </button>
          ))}
          <label className="relative flex min-h-[64px] items-center gap-3">
            <Icon name="globe" />
            <span className="flex-1">
              <span className="block text-sm font-semibold">{tr("Language")}</span>
              <span className="text-xs text-ink-soft">{APP_LANGUAGES.find(([c]) => appLanguage.toLowerCase().startsWith(c))?.[1] ?? appLanguage}</span>
            </span>
            <Icon name="chevron" size={18} className="text-ink-soft" />
            <select aria-label={tr("Language")} value={APP_LANGUAGES.find(([c]) => appLanguage.toLowerCase().startsWith(c))?.[0] ?? "en"} onChange={(e) => setAppLanguage(e.target.value)} className="absolute inset-0 cursor-pointer opacity-0">
              {APP_LANGUAGES.map(([c, name]) => <option key={c} value={c}>{name}</option>)}
            </select>
          </label>
        </div>

        <AccountPrivacy />

        <button onClick={handleSignOut} className="card flex min-h-[60px] items-center gap-3 text-left text-sm font-semibold text-red-700">
          <span className="flex-1">{tr("Sign out")}</span>
          <Icon name="chevron" size={18} />
        </button>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-cream flex flex-col pb-24">
      {/* Header */}
      <header className="sticky top-0 z-20 flex items-center justify-between gap-2 bg-cream px-4 py-3">
        <div className="flex items-center gap-3">
          <button
            onClick={() => setEditing(false)}
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-line bg-white"
            aria-label={tr("Back")}
          >
            <Icon name="chevron" className="rotate-180" />
          </button>
          <div>
            <h1 className="font-display text-lg font-bold">{t.profileTitle}</h1>
            <p className="text-[11px] text-ink-soft">
              {village ? `${village}, ${district}` : tr("Manage farm & account")}
            </p>
          </div>
        </div>

        <button
          onClick={handleSaveChanges}
          disabled={saving}
          className="px-4 py-1.5 rounded-full bg-forest text-white text-xs font-bold shadow-sm  active:scale-95 transition-all disabled:opacity-50"
        >
          {saving ? t.saving : t.saveChanges}
        </button>
      </header>

      <main className="max-w-md w-full mx-auto p-4 space-y-5 lg:max-w-[1180px] lg:grid lg:grid-cols-2 lg:items-start lg:gap-6 lg:space-y-0 lg:p-8">
        {saveSuccess && (
          <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-xl text-xs font-medium flex items-center gap-2">
            <span>✓</span>
            <span>{tr("Profile and farm details successfully saved to Supabase!")}</span>
          </div>
        )}

        {errorMessage && (
          <div className="p-3 bg-red-50 border border-red-200 text-red-800 rounded-xl text-xs font-medium">
            {errorMessage}
          </div>
        )}

        {/* Farmer Header Summary Card */}
        <div className="card flex items-center gap-3.5">
          <div className="flex h-14 w-14 items-center justify-center rounded-full bg-forest font-display text-xl font-bold text-white">
            {(fullName || "F").charAt(0).toUpperCase()}
          </div>
          <div className="flex-1 min-w-0">
            <h2 className="text-base font-bold text-forest truncate">
              {fullName || tr("Farmer Name")}
            </h2>
            <p className="text-xs text-ink-soft truncate">
              {village ? `${village}, ` : ""}{district}, {stateName}
            </p>
            <div className="flex items-center gap-2 mt-1">
              <span
                className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                  onboardingStatus === "complete"
                    ? "bg-emerald-100 text-emerald-800"
                    : "bg-amber-100 text-amber-800"
                }`}
              >
                {onboardingStatus === "complete" ? t.onboardingCompleteBadge : t.onboardingDraftBadge}
              </span>
              <span className="text-[10px] text-ink-soft">
                {t.profileCompletion} {completion.percentage}%
              </span>
            </div>
          </div>
        </div>

        {/* Account Security Card (Real Sign-In Method + Identity Linking) */}
        <div className="card space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="section-title">
              {prefLang === "kn" ? "ಖಾತೆ ಭದ್ರತೆ" : tr("Account security")}
            </h3>
            <span className="text-[11px] font-bold text-forest bg-forest/10 px-2.5 py-0.5 rounded-full">
              {accountSecurity?.sign_in_method || (phoneVerified ? tr("Mobile OTP") : isEmailVerified ? tr("Email OTP") : tr("Signed in"))}
            </span>
          </div>

          <div className="divide-y divide-line text-xs">
            <div className="py-2 flex items-center justify-between gap-2">
              <span className="text-ink-soft font-medium">{prefLang === "kn" ? "ಸೈನ್-ಇನ್ ವಿಧಾನ" : tr("Sign-in method")}</span>
              <span className="font-bold text-ink">
                {accountSecurity?.sign_in_method || (phoneVerified ? tr("Mobile OTP") : isEmailVerified ? tr("Email OTP") : tr("Signed in"))}
              </span>
            </div>

            <div className="py-2 flex items-center justify-between gap-2">
              <span className="text-ink-soft font-medium">{prefLang === "kn" ? "ಮೊಬೈಲ್" : tr("Mobile")}</span>
              <div className="flex items-center gap-2">
                {phoneVerified ? (
                  <span className="text-[11px] font-bold text-emerald-700 bg-emerald-50 px-2.5 py-0.5 rounded-full border border-emerald-200">
                    ✓ {prefLang === "kn" ? "ಪರಿಶೀಲಿತ" : tr("Verified")} {accountSecurity?.phone_masked || phone}
                  </span>
                ) : (
                  <>
                    <span className="text-amber-700 font-semibold">{prefLang === "kn" ? "ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ" : tr("Not verified")}</span>
                    <button
                      type="button"
                      onClick={() => {
                        setLinkMode("mobile");
                        setLinkInput("");
                        setLinkCode("");
                        setLinkCodeSent(false);
                        setLinkError(null);
                      }}
                      className="rounded-full border border-forest bg-cream px-2.5 py-0.5 text-[11px] font-bold text-forest"
                    >
                      {prefLang === "kn" ? "ಮೊಬೈಲ್ ಸೇರಿಸಿ" : tr("Add mobile")}
                    </button>
                  </>
                )}
              </div>
            </div>

            <div className="py-2 flex items-center justify-between gap-2">
              <span className="text-ink-soft font-medium">{prefLang === "kn" ? "ಇಮೇಲ್" : tr("Email")}</span>
              <div className="flex items-center gap-2">
                {isEmailVerified ? (
                  <span className="text-[11px] font-bold text-emerald-700 bg-emerald-50 px-2.5 py-0.5 rounded-full border border-emerald-200">
                    ✓ {prefLang === "kn" ? "ಪರಿಶೀಲಿತ" : tr("Verified")} {accountSecurity?.email_masked || user?.email || ""}
                  </span>
                ) : (
                  <>
                    <span className="text-amber-700 font-semibold">{prefLang === "kn" ? "ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ" : tr("Not verified")}</span>
                    <button
                      type="button"
                      onClick={() => {
                        setLinkMode("email");
                        setLinkInput("");
                        setLinkCode("");
                        setLinkCodeSent(false);
                        setLinkError(null);
                      }}
                      className="rounded-full border border-forest bg-cream px-2.5 py-0.5 text-[11px] font-bold text-forest"
                    >
                      {prefLang === "kn" ? "ಇಮೇಲ್ ಸೇರಿಸಿ" : tr("Add email")}
                    </button>
                  </>
                )}
              </div>
            </div>

            <div className="py-2 flex items-center justify-between gap-2">
              <span className="text-ink-soft font-medium">Google</span>
              <span className={`font-bold ${accountSecurity?.google_linked ? "text-emerald-700" : "text-ink-soft"}`}>
                {accountSecurity?.google_linked
                  ? prefLang === "kn"
                    ? "✓ ಜೋಡಿಸಲಾಗಿದೆ"
                    : tr("✓ Linked")
                  : prefLang === "kn"
                    ? "ಜೋಡಿಸಲಾಗಿಲ್ಲ"
                    : tr("Not linked")}
              </span>
            </div>
          </div>

          {linkNotice && (
            <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-2.5 text-xs text-emerald-800 font-semibold">
              {linkNotice}
            </div>
          )}

          {linkMode && (
            <div className="rounded-xl bg-cream border border-line p-3 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-forest">
                  {linkMode === "mobile"
                    ? prefLang === "kn"
                      ? "ಮೊಬೈಲ್ ಸಂಖ್ಯೆ ಜೋಡಿಸಿ (OTP)"
                      : tr("Verify & link mobile (OTP)")
                    : prefLang === "kn"
                      ? "ಇಮೇಲ್ ಜೋಡಿಸಿ (OTP)"
                      : tr("Verify & link email (OTP)")}
                </span>
                <button
                  type="button"
                  onClick={() => setLinkMode(null)}
                  className="text-xs text-ink-soft underline"
                >
                  {tr("Cancel")}
                </button>
              </div>

              {!linkCodeSent ? (
                <div className="flex gap-2">
                  <input
                    type={linkMode === "mobile" ? "tel" : "email"}
                    value={linkInput}
                    onChange={(e) => setLinkInput(e.target.value)}
                    placeholder={linkMode === "mobile" ? "98765 43210" : "you@example.com"}
                    className="flex-1 rounded-xl border border-line bg-white px-3 py-2 text-xs font-medium"
                  />
                  <button
                    type="button"
                    disabled={linkBusy}
                    onClick={async () => {
                      setLinkError(null);
                      setLinkBusy(true);
                      if (linkMode === "mobile") {
                        if (widgetConfig && !isNativeCapacitorRuntime()) {
                          const clean10 = normalizeNationalPhone(linkInput);
                          if (!clean10) {
                            setLinkBusy(false);
                            setLinkError(tr("Enter a valid 10-digit Indian mobile number starting with 6–9."));
                            return;
                          }
                          const widgetRes = await runMsg91WidgetVerification(clean10, widgetConfig);
                          if (!widgetRes.otp) {
                            setLinkBusy(false);
                            setLinkError(widgetRes.error || tr("Verification was not completed. Please try again."));
                            return;
                          }
                          const res = await verifyPhoneOtp(clean10, widgetRes.otp, { intent: "link" });
                          setLinkBusy(false);
                          if (res.error) {
                            setLinkError(res.error);
                            return;
                          }
                          await refreshAccountSecurity();
                          setLinkMode(null);
                          setLinkNotice(
                            prefLang === "kn"
                              ? "ಖಾತೆಗೆ ಯಶಸ್ವಿಯಾಗಿ ಜೋಡಿಸಲಾಗಿದೆ!"
                              : tr("Successfully verified and linked to your account!"),
                          );
                          return;
                        }
                        const r = await signInWithPhone(linkInput, { intent: "link" });
                        setLinkBusy(false);
                        if (r.error) setLinkError(r.error);
                        else setLinkCodeSent(true);
                      } else {
                        try {
                          await signInWithEmail(linkInput, { intent: "link" });
                          setLinkCodeSent(true);
                        } catch (err: unknown) {
                          setLinkError(err instanceof Error ? err.message : tr("Failed to send code."));
                        } finally {
                          setLinkBusy(false);
                        }
                      }
                    }}
                    className="rounded-xl bg-forest px-3.5 py-2 text-xs font-bold text-cream disabled:opacity-50"
                  >
                    {linkBusy ? "…" : tr("Send OTP")}
                  </button>
                </div>
              ) : (
                <div className="flex gap-2">
                  <input
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    value={linkCode}
                    onChange={(e) => setLinkCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                    placeholder={tr("6-digit OTP")}
                    className="flex-1 rounded-xl border border-line bg-white px-3 py-2 text-xs font-bold tracking-widest"
                  />
                  <button
                    type="button"
                    disabled={linkBusy || linkCode.length !== 6}
                    onClick={async () => {
                      setLinkError(null);
                      setLinkBusy(true);
                      const res =
                        linkMode === "mobile"
                          ? await verifyPhoneOtp(linkInput, linkCode, { intent: "link" })
                          : await verifyEmailOtp(linkInput, linkCode, { intent: "link" });
                      setLinkBusy(false);
                      if (res.error) {
                        setLinkError(res.error);
                        return;
                      }
                      await refreshAccountSecurity();
                      setLinkMode(null);
                      setLinkNotice(
                        prefLang === "kn"
                          ? "ಖಾತೆಗೆ ಯಶಸ್ವಿಯಾಗಿ ಜೋಡಿಸಲಾಗಿದೆ!"
                          : tr("Successfully verified and linked to your account!"),
                      );
                    }}
                    className="rounded-xl bg-forest px-3.5 py-2 text-xs font-bold text-cream disabled:opacity-50"
                  >
                    {tr("Verify")}
                  </button>
                </div>
              )}

              {linkError && <div className="text-xs text-red-700">{linkError}</div>}
            </div>
          )}

          <p className="text-[10px] text-ink-soft leading-normal">{t.phoneNoticeKYC}</p>
        </div>

        {/* Basic Details */}
        <div className="card space-y-3.5">
          <h3 className="section-title">{tr("Basic Details")}</h3>
          <div>
            <label className="block text-xs font-bold text-ink mb-1">{t.fullNameLabel}</label>
            <input
              type="text"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder={tr("e.g. Ramesh Gowda")}
              className="field"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-ink mb-1.5">{t.prefLangLabel}</label>
            <div className="grid grid-cols-2 gap-2">
              {SUPPORTED_LANGUAGES.map((lang) => (
                <button
                  key={lang.code}
                  type="button"
                  onClick={() => setPrefLang(lang.code)}
                  className={`p-2.5 rounded-xl border text-xs font-bold transition-all text-left flex items-center justify-between ${
                    prefLang === lang.code
                      ? "border-forest bg-forest text-white"
                      : "border-line bg-white text-ink hover:bg-forest/5"
                  }`}
                >
                  <span>{lang.native}</span>
                  {prefLang === lang.code && <span>✓</span>}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Location Section */}
        <div className="card space-y-3.5">
          <h3 className="section-title">
            {t.stepLocationTitle}
          </h3>

          <div>
            <label className="block text-xs font-bold text-ink mb-1">{t.stateLabel}</label>
            <select
              value={stateName}
              onChange={(e) => setStateName(e.target.value)}
              className="field"
            >
              <option value="Karnataka">{tr("Karnataka")}</option>
              <option value="Andhra Pradesh">{tr("Andhra Pradesh")}</option>
              <option value="Tamil Nadu">{tr("Tamil Nadu")}</option>
              <option value="Maharashtra">{tr("Maharashtra")}</option>
              <option value="Other">{tr("Other")}</option>
            </select>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-xs font-bold text-ink mb-1">{t.districtLabel}</label>
              {stateName === "Karnataka" ? (
                <select
                  value={district}
                  onChange={(e) => {
                    setDistrict(e.target.value);
                    setTaluk("");
                  }}
                  className="field"
                >
                  {Object.keys(KARNATAKA_LOCATION_DATA).map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  value={district}
                  onChange={(e) => setDistrict(e.target.value)}
                  className="field"
                />
              )}
            </div>

            <div>
              <label className="block text-xs font-bold text-ink mb-1">{t.talukLabel}</label>
              {availableTaluks.length > 0 ? (
                <select
                  value={taluk}
                  onChange={(e) => setTaluk(e.target.value)}
                  className="field"
                >
                  <option value="">{t.selectTaluk}</option>
                  {availableTaluks.map((tlk) => (
                    <option key={tlk} value={tlk}>
                      {tlk}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  value={taluk}
                  onChange={(e) => setTaluk(e.target.value)}
                  className="field"
                />
              )}
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-ink mb-1">{t.villageLabel}</label>
            <input
              type="text"
              value={village}
              onChange={(e) => setVillage(e.target.value)}
              placeholder={tr("e.g. Dudda")}
              className="field"
            />
          </div>
        </div>

        {/* Farms & Crops Management */}
        <div className="card space-y-3.5">
          <div className="flex items-center justify-between">
            <h3 className="section-title">
              {tr("Farms (")}{farms.length})
            </h3>
            <button
              type="button"
              onClick={addFarm}
              className="text-xs font-bold text-forest underline "
            >
              {tr("+ Add Farm")}
            </button>
          </div>

          {farms.length > 1 && (
            <div className="flex gap-2 overflow-x-auto pb-1">
              {farms.map((f, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => setSelectedFarmIdx(idx)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold whitespace-nowrap ${
                    selectedFarmIdx === idx
                      ? "bg-forest text-white"
                      : "bg-forest/5 text-forest border border-line"
                  }`}
                >
                  {f.name || tr("Farm {n}", idx + 1)}
                </button>
              ))}
            </div>
          )}

          {farms[selectedFarmIdx] && (
            <div className="space-y-3 border-t border-line pt-3">
              <div>
                <label className="block text-xs font-bold text-ink mb-1">{tr("Farm Name")}</label>
                <input
                  type="text"
                  value={farms[selectedFarmIdx].name}
                  onChange={(e) => updateFarm(selectedFarmIdx, { name: e.target.value })}
                  className="field"
                />
              </div>

              <div>
                <label className="block text-xs font-bold text-ink mb-1">{t.landAreaLabel}</label>
                <div className="flex gap-2">
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={farms[selectedFarmIdx].area_value ?? ""}
                    onChange={(e) =>
                      updateFarm(selectedFarmIdx, {
                        area_value: e.target.value === "" ? "" : parseFloat(e.target.value),
                        measurement_method: "manual"
                      })
                    }
                    placeholder={tr("Optional")}
                    className="field flex-1"
                  />
                  <select
                    value={farms[selectedFarmIdx].area_unit}
                    onChange={(e) =>
                      updateFarm(selectedFarmIdx, { area_unit: e.target.value as any })
                    }
                    className="w-28 h-10 px-2 rounded-xl border border-line text-xs text-forest font-bold bg-forest/5"
                  >
                    <option value="acres">{tr("Acres")}</option>
                    <option value="guntas">{tr("Guntas")}</option>
                    <option value="hectares">{tr("Hectares")}</option>
                    <option value="sqft">{tr("Sq. ft.")}</option>
                  </select>
                </div>
              </div>

              {/* Standing Crops on this farm */}
              <div>
                <label className="block text-xs font-bold text-ink mb-1.5">
                  {tr("Standing Crops on this Farm")}
                </label>
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {COMMON_CROPS.map((cName) => {
                    const isSel = currentCrops.some(
                      (c) => c.crop_name.toLowerCase() === cName.toLowerCase()
                    );
                    return (
                      <button
                        key={cName}
                        type="button"
                        onClick={() => toggleCrop(cName)}
                        className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${
                          isSel
                            ? "bg-forest text-white border-forest"
                            : "bg-white text-ink border-line hover:bg-forest/5"
                        }`}
                      >
                        {isSel ? `✓ ${cName}` : `+ ${cName}`}
                      </button>
                    );
                  })}
                </div>

                <div className="flex gap-2">
                  <input
                    type="text"
                    value={newCropName}
                    onChange={(e) => setNewCropName(e.target.value)}
                    placeholder={tr("Add custom crop...")}
                    className="field flex-1"
                  />
                  <button
                    type="button"
                    onClick={addCustomCrop}
                    className="px-3 h-9 bg-forest text-white text-xs font-bold rounded-lg"
                  >
                    {tr("Add")}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Notification Preferences */}
        <div className="card space-y-3">
          <h3 className="section-title">
            {t.notificationsTitle}
          </h3>

          <label className="flex items-center justify-between p-2 rounded-lg hover:bg-forest/5 cursor-pointer">
            <span className="text-xs font-medium text-ink">{t.smsAlerts}</span>
            <input
              type="checkbox"
              checked={notifications.sms}
              onChange={(e) =>
                setNotifications((n) => ({ ...n, sms: e.target.checked }))
              }
              className="w-4 h-4 text-forest rounded focus:ring-forest"
            />
          </label>

          <label className="flex items-center justify-between p-2 rounded-lg hover:bg-forest/5 cursor-pointer">
            <span className="text-xs font-medium text-ink">{t.whatsappReports}</span>
            <input
              type="checkbox"
              checked={notifications.whatsapp}
              onChange={(e) =>
                setNotifications((n) => ({ ...n, whatsapp: e.target.checked }))
              }
              className="w-4 h-4 text-forest rounded focus:ring-forest"
            />
          </label>

          <label className="flex items-center justify-between p-2 rounded-lg hover:bg-forest/5 cursor-pointer">
            <span className="text-xs font-medium text-ink">{t.weatherAlerts}</span>
            <input
              type="checkbox"
              checked={notifications.weather_alerts}
              onChange={(e) =>
                setNotifications((n) => ({ ...n, weather_alerts: e.target.checked }))
              }
              className="w-4 h-4 text-forest rounded focus:ring-forest"
            />
          </label>
        </div>

        {/* Account Details & Sign Out */}
        <div className="card space-y-3">
          <div className="flex items-center justify-between text-xs text-ink-soft">
            <span>{t.accountCreated}</span>
            <span className="font-mono">
              {user?.created_at ? new Date(user.created_at).toLocaleDateString() : tr("Active")}
            </span>
          </div>

          <button
            type="button"
            onClick={handleSignOut}
            className="w-full h-11 rounded-xl border border-red-200 text-red-600 font-bold text-xs hover:bg-red-50 active:scale-95 transition-all flex items-center justify-center gap-1.5"
          >
            <span>🚪</span>
            <span>{t.logoutBtn}</span>
          </button>
        </div>

        <AccountPrivacy />
      </main>
    </div>
  );
}
