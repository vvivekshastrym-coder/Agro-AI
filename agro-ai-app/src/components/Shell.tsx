import { tr } from "../lib/tr";
import { useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate, Link } from "react-router-dom";
import { LgKey, useLg } from "../lib/logisticsText";
import { useApp } from "../lib/AppContext";
import { getDiagnosisQuota } from "../lib/ai";
import { Icon, type IconName } from "./Icon";
import { AgroLogo } from "./AgroLogo";

const LANGS = [
  { code: "kn", label: "ಕನ್ನಡ" },
  { code: "en", label: "English" },
  { code: "hi", label: "हिंदी" },
  { code: "te", label: "తెలుగు" },
  { code: "ta", label: "தமிழ்" }
];

export function TopBar() {
  const { language, setLanguage } = useApp();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [dailyLimit, setDailyLimit] = useState<number | null>(null);
  const code = LANGS.find((l) => language.toLowerCase().startsWith(l.code) || language === l.label)?.code ?? "en";

  useEffect(() => {
    getDiagnosisQuota().then((q) => setDailyLimit(q.daily_limit)).catch(() => setDailyLimit(null));
  }, []);

  // The design shows this header on the six main tabs only; inner screens carry their own title.
  if (!TABS.some((t) => t.to === pathname)) return null;

  return (
    <header className="flex h-[68px] items-center justify-between gap-2 border-b border-line bg-cream px-3.5">
      <button onClick={() => navigate("/")} className="flex items-center gap-2">
        <AgroLogo className="h-10 w-10 rounded-full bg-white object-cover" textClassName="text-xs font-bold text-forest" />
        <span className="whitespace-nowrap font-display text-[19px] font-bold text-forest">Agro AI</span>
      </button>
      <div className="flex items-center gap-1.5">
        {dailyLimit !== null && (
          <button onClick={() => navigate("/diagnose")} className="pill !border-forest !px-3 !text-forest">{tr("Free ·")}{" "}{dailyLimit}/day</button>
        )}
        <label className="pill relative !px-3">
          <Icon name="globe" size={16} className="text-forest" />
          {code.toUpperCase()}
          <select aria-label={tr("Language")} value={code} onChange={(e) => setLanguage(e.target.value)} className="absolute inset-0 cursor-pointer opacity-0">
            {LANGS.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
          </select>
        </label>
        <button onClick={() => navigate("/profile")} aria-label={tr("Account")} className="flex h-11 w-11 items-center justify-center rounded-full border border-line bg-white text-forest">
          <Icon name="user" />
        </button>
      </div>
    </header>
  );
}

const DESKTOP_LINKS = [
  { to: "/", label: "Home", end: true },
  { to: "/diagnose", label: "Diagnose" },
  { to: "/agro-gpt", label: "Agro GPT" },
  { to: "/weather", label: "Weather" },
  { to: "/market", label: "Mandi Market" },
  { to: "/pest-radar", label: "Pest Radar" },
  { to: "/more", label: "More" }
];

export function Sidebar() {
  return (
    <aside className="sticky top-0 hidden h-screen flex-col bg-forest-deep p-4 text-white lg:flex">
      <NavLink to="/" className="flex items-center gap-2.5 px-3 pb-7 pt-2 font-display text-xl font-bold">
        <AgroLogo className="w-8 h-8 rounded-full object-cover border border-white/25" textClassName="text-xs font-bold text-white" />
        <span>Agro AI</span>
      </NavLink>
      <nav aria-label={tr("Main navigation")} className="flex flex-col gap-1">
        {DESKTOP_LINKS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            aria-label={tr(item.label)}
            className={({ isActive }) => `min-h-11 rounded-xl px-4 py-3 text-sm font-semibold transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-saffron ${isActive ? "bg-white text-forest" : "text-[#CFE3D1] hover:bg-white/10"}`}
          >
            {tr(item.label)}
          </NavLink>
        ))}
      </nav>
      <NavLink to="/profile" className={({ isActive }) => `mt-auto min-h-11 rounded-xl px-4 py-3 text-sm font-semibold hover:bg-white/10 ${isActive ? "bg-white text-forest" : "text-[#CFE3D1]"}`}>
        {tr("Account and security")}
      </NavLink>
    </aside>
  );
}

export function DesktopHeader() {
  const { language, setLanguage, profile } = useApp();
  const location = useLocation();
  const navigate = useNavigate();
  const title = DESKTOP_LINKS.find((item) => item.to === location.pathname)?.label ?? "Account and security";

  return (
    <header className="hidden items-center justify-between border-b border-line bg-cream/95 px-8 py-4 backdrop-blur lg:flex">
      <h1 className="font-display text-xl font-bold text-forest">{tr(title)}</h1>
      <div className="flex items-center gap-4">
        <label className="sr-only" htmlFor="desktop-language">{tr("Language")}</label>
        <select id="desktop-language" value={language} onChange={(event) => setLanguage(event.target.value)} className="min-h-11 rounded-full border border-line bg-white px-3 text-sm text-forest focus-visible:outline focus-visible:outline-2 focus-visible:outline-forest">
          {LANGS.map((item) => <option key={item.code} value={item.code}>{item.label}</option>)}
        </select>
        <button onClick={() => navigate("/profile")} className="min-h-11 rounded-full border border-line bg-white px-4 text-sm font-semibold text-forest hover:bg-leaf-pale focus-visible:outline focus-visible:outline-2 focus-visible:outline-forest">
          {profile?.full_name || tr("Account")}
        </button>
      </div>
    </header>
  );
}

const TABS: { to: string; label: string; icon: IconName; end?: boolean }[] = [
  { to: "/", label: "Home", icon: "home", end: true },
  { to: "/diagnose", label: "Diagnose", icon: "scan" },
  { to: "/agro-gpt", label: "Agro GPT", icon: "chat" },
  { to: "/weather", label: "Weather", icon: "cloud" },
  { to: "/more", label: "More", icon: "menu" }
];

const DRIVER_TABS: { tab: string; icon: IconName; label: LgKey }[] = [
  { tab: "", icon: "truck", label: "tabJobs" },
  { tab: "trips", icon: "pin", label: "tabTrips" },
  { tab: "balance", icon: "card", label: "tabBalance" },
  { tab: "profile", icon: "user", label: "tabProfile" }
];

/** Takes the place of the farmer's bottom bar while in driver mode. */
export function DriverNav() {
  const { search } = useLocation();
  const { t } = useLg();
  const current = new URLSearchParams(search).get("tab") || "";
  return (
    <nav aria-label={tr("Driver navigation")} className="flex border-t border-line bg-white pb-[env(safe-area-inset-bottom)]">
      {DRIVER_TABS.map((item) => {
        const on = current === item.tab;
        return (
          <Link key={item.label} to={item.tab ? `/driver?tab=${item.tab}` : "/driver"} replace aria-current={on ? "page" : undefined}
            className={`flex min-h-[64px] flex-1 flex-col items-center justify-center gap-1 text-[11px] font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-forest ${on ? "text-forest" : "text-ink-soft"}`}>
            <span className={`rounded-full px-3.5 py-0.5 ${on ? "bg-leaf-pale" : ""}`}><Icon name={item.icon} size={22} /></span>
            {t(item.label)}
          </Link>
        );
      })}
    </nav>
  );
}

export function BottomNav() {
  const { pathname } = useLocation();
  if (pathname === "/driver") return <DriverNav />;
  return (
    <nav aria-label={tr("Main navigation")} className="flex border-t border-line bg-white pb-[env(safe-area-inset-bottom)]">
      {TABS.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end={t.end}
          className={({ isActive }) =>
            `relative flex min-h-[64px] flex-1 flex-col items-center justify-center gap-1 text-[11px] font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-forest ${
              isActive ? "text-forest" : "text-ink-soft"
            }`
          }
        >
          {({ isActive }) => (
            <>
              {isActive && <span className="absolute top-0 h-[3px] w-6 rounded-full bg-saffron" />}
              <Icon name={t.icon} size={22} />
              {tr(t.label)}
            </>
          )}
        </NavLink>
      ))}
    </nav>
  );
}
