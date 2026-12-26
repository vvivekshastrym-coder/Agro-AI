import { tr } from "../lib/tr";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import OpenedNotice from "../components/OpenedNotice";
import { useApp } from "../lib/AppContext";
import { lg } from "../lib/logisticsApi";
import { useLg } from "../lib/logisticsText";
import { AgroLogo } from "../components/AgroLogo";
import { Icon, type IconName } from "../components/Icon";
import { getDiagnosisQuota, type DiagnosisQuota } from "../lib/ai";
import { getDiagnosisHistory, type DiagnosisHistoryItem } from "../lib/phase2Api";
import { calculateProfileCompletion } from "../lib/farmerProfile";

const BANNERS: { to: string; tag: string; title: string; text: string; cta: string; icon: IconName; card: string; button: string }[] = [
  { to: "/transport", tag: "Transport", title: "Harvest ready? Book a truck", text: "See the full fare first. Pay the driver directly.", cta: "Book now", icon: "truck", card: "bg-forest text-cream", button: "bg-saffron text-ink" },
  { to: "/mart", tag: "Agro AI Mart", title: "Fresh from farms near you", text: "Buy from verified sellers.", cta: "Shop now", icon: "shop", card: "bg-saffron text-ink", button: "bg-forest text-white" },
  { to: "/mart/seller", tag: "For sellers", title: "Got produce to sell?", text: "Reach buyers on Agro AI Mart.", cta: "Start selling", icon: "leaf", card: "bg-ink text-cream", button: "bg-saffron text-ink" },
];

const SHORTCUTS: { to: string; icon: IconName; label: string; sub: string }[] = [
  { to: "/diagnose", icon: "scan", label: "Diagnose crop", sub: "Photo → instant analysis" },
  { to: "/agro-gpt", icon: "chat", label: "Ask Agro GPT", sub: "In your language" },
  { to: "/weather", icon: "cloud", label: "Weather", sub: "Live local forecast" },
  { to: "/market", icon: "trend", label: "Mandi prices", sub: "Latest reported rates" },
];

function greeting() {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

export default function Home() {
  const { profile, farms } = useApp();
  const navigate = useNavigate();
  const { t } = useLg();
  const [isDriver, setIsDriver] = useState(false);   // the server says yes only for an approved driver account
  const [quota, setQuota] = useState<DiagnosisQuota | null>(null);
  const [reports, setReports] = useState<DiagnosisHistoryItem[] | null>(null);

  useEffect(() => {
    lg.get("/driver/me").then(() => setIsDriver(true)).catch(() => setIsDriver(false));
    getDiagnosisQuota().then(setQuota).catch(() => setQuota(null));
    getDiagnosisHistory().then((r) => setReports(r.items)).catch(() => setReports(null));
  }, []);

  const completion = calculateProfileCompletion(profile, farms);
  const isProfileIncomplete = !profile || profile.onboarding_status !== "complete";
  const firstName = profile?.full_name?.split(" ")[0];

  return (
    <div className="flex flex-col gap-3.5 py-3 lg:py-6">
      <div className="no-scrollbar flex snap-x snap-mandatory gap-3 overflow-x-auto scroll-px-4 px-4">
        {BANNERS.map((b) => (
          <button key={b.to} onClick={() => navigate(b.to)} className={`relative flex h-[196px] w-[86%] max-w-[320px] shrink-0 snap-start flex-col items-start overflow-hidden rounded-[22px] p-4 text-left ${b.card}`}>
            <span className="text-[11px] font-bold uppercase tracking-wide opacity-85">{tr(b.tag)}</span>
            <span className="mt-1.5 max-w-[210px] font-display text-[23px] font-bold leading-tight">{tr(b.title)}</span>
            <span className="mt-1.5 max-w-[190px] text-[12.5px] leading-snug opacity-90">{tr(b.text)}</span>
            <span className={`mt-auto inline-flex h-11 items-center gap-1.5 rounded-full px-4 text-sm font-bold ${b.button}`}>{tr(b.cta)}<Icon name="chevron" size={16} /></span>
            <Icon name={b.icon} size={84} className="absolute bottom-3 right-3 opacity-30" />
          </button>
        ))}
      </div>

      <div className="flex flex-col gap-3.5 px-4">
        <OpenedNotice />

        {isDriver && (
          <button onClick={() => navigate("/driver")} className="card flex items-center justify-between gap-3 !border-forest text-left">
            <span>
              <span className="block text-sm font-semibold">{t("driverMode")}</span>
              <span className="text-xs text-ink-soft">{t("driverModeHint")}</span>
            </span>
            <Icon name="chevron" size={18} />
          </button>
        )}

        {isProfileIncomplete && (
          <button onClick={() => navigate("/onboarding")} className="card flex items-center justify-between gap-3 !bg-saffron-pale text-left">
            <span>
              <span className="block text-sm font-semibold">{tr("Complete your profile (")}{completion.percentage}%)</span>
              <span className="text-xs text-ink-soft">{tr("Add your village, land and crops for better advice.")}</span>
            </span>
            <Icon name="chevron" size={18} />
          </button>
        )}

        <div className="relative rounded-[20px] bg-forest p-4 text-cream">
          <AgroLogo className="absolute right-3.5 top-3.5 h-11 w-11 rounded-full bg-white object-cover" />
          <p className="text-xs opacity-85">{tr(greeting())}{firstName ? `, ${firstName}` : ""}</p>
          <h1 className="mt-1 max-w-[240px] font-display text-[21px] font-bold leading-tight">{tr("What's happening on your farm today?")}</h1>
        </div>

        {quota && (
          <div className="card !border-l-4 !border-l-forest !py-3">
            <p className="text-sm font-semibold">{tr("Free Plan · Leaf Diagnosis")}</p>
            <p className="text-xs text-ink-soft">{quota.remaining_diagnoses} of {quota.daily_limit}{" "}{tr("left today · resets at midnight IST")}</p>
          </div>
        )}

        <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
          {SHORTCUTS.map((s) => (
            <button key={s.to} onClick={() => navigate(s.to)} className="card flex flex-col items-start gap-1 !p-3.5 text-left">
              <span className="mb-1 flex h-10 w-10 items-center justify-center rounded-xl bg-leaf-pale text-forest"><Icon name={s.icon} size={22} /></span>
              <span className="text-sm font-semibold">{tr(s.label)}</span>
              <span className="text-[11.5px] text-ink-soft">{tr(s.sub)}</span>
            </button>
          ))}
        </div>

        <button onClick={() => navigate("/schemes")} className="card flex items-center gap-3 !border-l-4 !border-l-saffron text-left">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-saffron-pale text-forest"><Icon name="bank" size={22} /></span>
          <span className="flex-1">
            <span className="block text-sm font-semibold">{tr("Government Schemes & Subsidies")}</span>
            <span className="text-xs text-ink-soft">{tr("PM-KISAN, PMFBY and state benefits")}</span>
          </span>
          <Icon name="chevron" size={18} />
        </button>

        <h2 className="section-title mt-1">{tr("Your reports")}</h2>
        {reports && reports.length > 0 ? (
          <div className="card divide-y divide-line !py-1">
            {reports.slice(0, 3).map((r) => (
              <button key={r.id} onClick={() => navigate("/diagnose")} className="flex w-full items-center justify-between gap-3 py-3 text-left">
                <span>
                  <span className="block text-sm font-semibold">{r.crop || tr("Crop check")}</span>
                  <span className="text-xs text-ink-soft">{r.disease || "—"}</span>
                </span>
                <span className="text-xs text-ink-soft">{r.created_at ? new Date(r.created_at).toLocaleDateString() : ""}</span>
              </button>
            ))}
          </div>
        ) : (
          <p className="card text-sm text-ink-soft">{tr("No diagnosis reports yet. Run a crop diagnosis to start building your farm history.")}</p>
        )}
      </div>
    </div>
  );
}
