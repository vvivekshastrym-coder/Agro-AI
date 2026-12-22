import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../lib/AppContext";
import { getCatalog, getPlanSnapshot, stopRenewal, type CatalogVersion, type CreditView, type FreeTier, type PlanSnapshotResult } from "../lib/plansApi";

// Plans in the app: shows the plan and credits the server returns (same account as the website). No Buy button here.
// Kannada is a draft for native review.
const TXT = {
  en: { title: "Plans", tagline: "One account. Everywhere.", shared: "Your plan and your limits are the same on the website and in the app.",
    plan: "Your plan", free: "Free", validTill: "Valid till", diag: "AI leaf diagnoses left", gpt: "AgroGPT questions left", full: "Full access",
    resetsDay: "Resets at midnight India time", resetsOn: "Resets on", ends: "Your plan ends soon.", stop: "Stop renewal reminders",
    stopSure: "Stop renewal reminders? Your plan stays active until its end date.", stopped: "Renewal reminders are stopped. Your plan runs until its end date.",
    offline: "You are offline. Showing your last known plan.", signIn: "Sign in to see your plan.", loading: "Loading…",
    failed: "Could not load your plan. Please try again.", popular: "Most popular", yourPlan: "Your plan", perDay: "per day", diagF: "AI leaf diagnoses", gptF: "AgroGPT questions", gptFull: "AgroGPT full access", soon: "Plans coming soon", soonB: "Paid plans are not on sale yet. Free access works as usual.", retry: "Try again", perMonth: "/ 30 days", gst: "Prices are plus GST.", all: "All plans", note: "AI results are advisory. Confirm with your local agriculture officer before treating." },
  kn: { title: "ಯೋಜನೆಗಳು", tagline: "ಒಂದು ಖಾತೆ. ಎಲ್ಲೆಡೆ.", shared: "ನಿಮ್ಮ ಯೋಜನೆ ಮತ್ತು ಮಿತಿಗಳು ವೆಬ್‌ಸೈಟ್ ಮತ್ತು ಆ್ಯಪ್‌ನಲ್ಲಿ ಒಂದೇ ಆಗಿರುತ್ತವೆ.",
    plan: "ನಿಮ್ಮ ಯೋಜನೆ", free: "ಉಚಿತ", validTill: "ಮಾನ್ಯತೆ", diag: "ಉಳಿದ AI ಎಲೆ ರೋಗ ಪತ್ತೆಗಳು", gpt: "ಉಳಿದ AgroGPT ಪ್ರಶ್ನೆಗಳು", full: "ಸಂಪೂರ್ಣ ಪ್ರವೇಶ",
    resetsDay: "ಭಾರತೀಯ ಸಮಯ ಮಧ್ಯರಾತ್ರಿ ಮರುಹೊಂದುತ್ತದೆ", resetsOn: "ಮರುಹೊಂದಿಕೆ ದಿನಾಂಕ", ends: "ನಿಮ್ಮ ಯೋಜನೆ ಶೀಘ್ರದಲ್ಲೇ ಮುಗಿಯುತ್ತದೆ.", stop: "ನವೀಕರಣ ಜ್ಞಾಪನೆ ನಿಲ್ಲಿಸಿ",
    stopSure: "ನವೀಕರಣ ಜ್ಞಾಪನೆಗಳನ್ನು ನಿಲ್ಲಿಸಬೇಕೇ? ನಿಮ್ಮ ಯೋಜನೆ ಅಂತಿಮ ದಿನಾಂಕದವರೆಗೆ ಮುಂದುವರಿಯುತ್ತದೆ.", stopped: "ನವೀಕರಣ ಜ್ಞಾಪನೆಗಳನ್ನು ನಿಲ್ಲಿಸಲಾಗಿದೆ. ನಿಮ್ಮ ಯೋಜನೆ ಅಂತಿಮ ದಿನಾಂಕದವರೆಗೆ ಮುಂದುವರಿಯುತ್ತದೆ.",
    offline: "ನೀವು ಆಫ್‌ಲೈನ್‌ನಲ್ಲಿದ್ದೀರಿ. ಕೊನೆಯ ಬಾರಿ ತಿಳಿದ ಯೋಜನೆಯನ್ನು ತೋರಿಸಲಾಗುತ್ತಿದೆ.", signIn: "ನಿಮ್ಮ ಯೋಜನೆ ನೋಡಲು ಸೈನ್ ಇನ್ ಮಾಡಿ.", loading: "ಲೋಡ್ ಆಗುತ್ತಿದೆ…",
    failed: "ನಿಮ್ಮ ಯೋಜನೆಯನ್ನು ಲೋಡ್ ಮಾಡಲಾಗಲಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.", popular: "ಹೆಚ್ಚು ಆಯ್ಕೆಯಾದದ್ದು", yourPlan: "ನಿಮ್ಮ ಯೋಜನೆ", perDay: "ಪ್ರತಿದಿನ", diagF: "AI ಎಲೆ ರೋಗ ಪತ್ತೆ", gptF: "AgroGPT ಪ್ರಶ್ನೆಗಳು", gptFull: "AgroGPT ಪೂರ್ಣ ಪ್ರವೇಶ", soon: "ಯೋಜನೆಗಳು ಶೀಘ್ರದಲ್ಲೇ", soonB: "ಪಾವತಿ ಯೋಜನೆಗಳು ಇನ್ನೂ ಮಾರಾಟಕ್ಕಿಲ್ಲ. ಉಚಿತ ಬಳಕೆ ಎಂದಿನಂತೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ.", retry: "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ", perMonth: "/ 30 ದಿನ", gst: "ಬೆಲೆಗಳಿಗೆ GST ಹೆಚ್ಚುವರಿ.", all: "ಎಲ್ಲಾ ಯೋಜನೆಗಳು", note: "AI ಫಲಿತಾಂಶಗಳು ಸಲಹೆ ಮಾತ್ರ. ಚಿಕಿತ್ಸೆಗೆ ಮೊದಲು ಸ್ಥಳೀಯ ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ." },
};
type Dict = Record<keyof typeof TXT.en, string>;

const dateOf = (iso: string | null | undefined, kn: boolean) =>
  iso ? new Date(iso).toLocaleDateString(kn ? "kn-IN" : "en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }) : "";

function CreditRow({ label, c, t, kn }: { label: string; c: CreditView; t: Dict; kn: boolean }) {
  const left = c.unlimited ? t.full : `${c.remaining ?? "–"}${c.limit != null ? ` / ${c.limit}` : ""}`;
  const reset = c.period === "daily_ist" ? t.resetsDay : c.reset_at ? `${t.resetsOn}: ${dateOf(c.reset_at, kn)}` : "";
  return (
    <div className="mb-2">
      <p className="m-0 text-base">{label}: <strong>{left}</strong></p>
      {reset && <p className="m-0 text-xs text-ink-soft">{reset}</p>}
    </div>
  );
}

export default function Plans() {
  const { language } = useApp();
  const kn = (language || "en").toLowerCase().startsWith("kn");
  const t: Dict = kn ? TXT.kn : TXT.en;
  const [res, setRes] = useState<PlanSnapshotResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [cat, setCat] = useState<{ free: FreeTier | null; versions: CatalogVersion[] } | null>(null);

  const load = useCallback(async () => {
    try { setRes(await getPlanSnapshot()); setError(null); }
    catch (e) { setError((e as { status?: number }).status === 401 ? t.signIn : t.failed); }
  }, [t.signIn, t.failed]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void getCatalog().then(setCat).catch(() => setCat({ free: null, versions: [] })); }, []);

  if (error) return <div className="px-4 py-4"><PageHeader title={t.title} /><p className="mt-4 text-[#8A4E0F]">{error}</p><button type="button" className="mt-3 min-h-[44px] rounded-xl border border-forest bg-white px-5 font-bold text-forest" onClick={() => void load()}>{t.retry}</button></div>;
  if (!res) return <div className="px-4 py-4"><PageHeader title={t.title} /><p className="mt-4">{t.loading}</p></div>;

  const { data, offline } = res;
  const p = data.current_plan;
  const paid = p.status === "active";
  const name = paid ? (kn && p.name_kn) || p.name : t.free;
  return (
    <div className="flex flex-col gap-1 px-4 py-4 pb-24 lg:p-8">
      <PageHeader title={t.title} />
      <h2 className="mt-3 font-display text-2xl font-bold text-forest">{t.tagline}</h2>
      <p className="mb-3 text-ink-soft">{t.shared}</p>
      {offline && <p role="status" className="mb-2.5 rounded-xl bg-[#FFF1D6] px-3 py-2 text-[13px]">{t.offline}</p>}
      <section className="mb-3 rounded-2xl border border-line bg-white p-4" aria-label={t.plan}>
        <h3 className="m-0 mb-1 text-[17px] font-bold text-forest">{t.plan}</h3>
        <p className="m-0 mb-2 text-xl font-extrabold">{name}</p>
        {paid && p.period_end && <p className="m-0 mb-2 text-ink-soft">{t.validTill}: {dateOf(p.period_end, kn)}</p>}
        <CreditRow label={t.diag} c={data.credits.diagnose_leaf} t={t} kn={kn} />
        <CreditRow label={t.gpt} c={data.credits.kisan_chat} t={t} kn={kn} />
        {data.renewal?.remind && <p className="mt-2 text-sm text-[#8A4E0F]">{t.ends} ({data.renewal.days_left})</p>}
        {p.cancel_at_period_end && <p className="mt-2 text-[13px] text-[#8A4E0F]">{t.stopped}</p>}
        {paid && !p.cancel_at_period_end && !offline && (
          <button type="button" className="mt-2.5 min-h-[44px] rounded-xl border border-forest bg-white px-5 font-bold text-forest"
            onClick={async () => {
              if (!window.confirm(t.stopSure)) return;
              try { await stopRenewal(); setMsg(t.stopped); await load(); } catch (e) { setMsg((e as Error).message); }
            }}>{t.stop}</button>
        )}
        {msg && <p role="status" className="mt-2 text-sm">{msg}</p>}
      </section>
      <h3 className="mt-2 text-[17px] font-bold text-forest">{t.all}</h3>
      {cat && cat.versions.length === 0 && (
        <p className="mb-3 rounded-xl bg-cream px-3 py-2 text-[15px]"><strong>{t.soon}</strong><br />{t.soonB}</p>
      )}
      <div className="mb-3 flex flex-col gap-3">
        {cat?.free && (
          <article aria-label={kn ? cat.free.name_kn : cat.free.name} className={`rounded-2xl border bg-white p-4 ${!paid ? "border-dashed border-forest" : "border-line"}`}>
            {!paid && <span className="mb-1 inline-block rounded-full bg-leaf px-2.5 py-0.5 text-xs font-bold text-white">{t.yourPlan}</span>}
            <h4 className="m-0 text-lg font-bold">{kn ? cat.free.name_kn : cat.free.name} <span className="text-base font-semibold">₹0</span></h4>
            <ul className="m-0 mt-1 list-none p-0 text-[15px]">
              <li>✓ {t.diagF}: {cat.free.limits.diagnose_leaf.limit} {t.perDay}</li>
              <li>✓ {t.gptF}: {cat.free.limits.kisan_chat.limit} {t.perDay}</li>
            </ul>
          </article>
        )}
        {cat?.versions.map((v) => {
          const d = v.entitlements.diagnose_leaf, g = v.entitlements.kisan_chat;
          const mine = paid && p.name === v.name;
          return (
            <article key={v.id} aria-label={(kn && v.name_kn) || v.name} className={`rounded-2xl border bg-white p-4 ${v.is_popular ? "border-forest shadow-md" : mine ? "border-dashed border-forest" : "border-line"}`}>
              {v.is_popular && <span className="mb-1 mr-2 inline-block rounded-full bg-forest px-2.5 py-0.5 text-xs font-bold text-white">{t.popular}</span>}
              {mine && <span className="mb-1 inline-block rounded-full bg-leaf px-2.5 py-0.5 text-xs font-bold text-white">{t.yourPlan}</span>}
              <h4 className="m-0 text-lg font-bold">{(kn && v.name_kn) || v.name}</h4>
              <p className="m-0 text-xl font-extrabold text-forest">₹{(v.price_minor / 100).toLocaleString("en-IN")} <span className="text-[13px] font-semibold text-ink">{t.perMonth}</span></p>
              <ul className="m-0 mt-1 list-none p-0 text-[15px]">
                {d?.enabled && <li>✓ {t.diagF}: {d.usage_limit == null ? t.full : `${d.usage_limit} ${t.perDay}`}</li>}
                {g?.enabled && <li>✓ {g.usage_limit == null ? t.gptFull : `${t.gptF}: ${g.usage_limit} ${t.perDay}`}</li>}
              </ul>
            </article>
          );
        })}
      </div>
      {cat && cat.versions.length > 0 && <p className="text-[13px]">{t.gst}</p>}
      <p className="mt-2 text-xs text-ink-soft">{t.note}</p>
    </div>
  );
}
