import { PageHeader } from "../components/PageHeader";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiUrl } from "../lib/api";
import { useApp } from "../lib/AppContext";

/**
 * Mandi prices entered by Agro AI staff (and government feed rows). Reads the same data as the website.
 * Prices update by themselves: a tiny change-token is checked every 30 s and the list reloads only when a
 * price was saved. The last loaded prices are kept for offline use. Nothing here is estimated: a crop with
 * no price says "Not updated yet", and trends appear only when at least two real days are saved.
 */

type Catalogue = {
  states: string[];
  markets: { id: string; name: string; name_kn: string | null; district: string; state: string }[];
  commodities: { name: string; name_kn: string | null; category: string | null }[];
  categories: string[];
};
type Item = {
  name: string; name_kn: string | null; category: string | null;
  price: { min: number; modal: number; max: number; unit: string; date: string; updated_at: string | null; variety: string; source: string } | null;
  age_days: number | null; old: boolean; trend: "up" | "down" | "flat" | null; trend_pct?: number;
  series: { date: string; modal: number }[];
};
type MarketData = { market: { id: string; name: string; name_kn: string | null; district: string; state: string }; items: Item[]; old_price_days: number; generated_at: string; version: string };

const CAT_KN: Record<string, string> = { vegetable: "ತರಕಾರಿ", fruit: "ಹಣ್ಣು", cereal: "ಧಾನ್ಯ", pulse: "ಬೇಳೆ", oilseed: "ಎಣ್ಣೆಬೀಜ", flower: "ಹೂವು", other: "ಇತರೆ", Plantation: "ತೋಟದ ಬೆಳೆ", Spices: "ಸಾಂಬಾರ ಪದಾರ್ಥ", Millets: "ಸಿರಿಧಾನ್ಯ", Commercial: "ವಾಣಿಜ್ಯ ಬೆಳೆ" };
const T = {
  en: {
    title: "Mandi Market", state: "State", district: "District", market: "Market (APMC)", chooseDistrict: "Choose district", chooseMarket: "Choose market",
    search: "Search crop in Kannada or English", all: "All", notUpdated: "Not updated yet", old: "Old price", offline: "Offline", min: "Min", max: "Max",
    modal: "Most common", updated: "Updated", ago: "ago", justNow: "just now", empty: "No crops to show.", pick: "Choose a district and market to see prices.",
    note: "Prices are collected by Agro AI staff and may differ from the actual market. Confirm before you sell.",
    live: "Updates by itself", loadFail: "Could not load prices.", lastLoaded: "Last loaded", priceDate: "Price date", up: "Rising", down: "Falling", flat: "Steady", refresh: "Refresh",
  },
  kn: {
    title: "ಮಂಡಿ ಮಾರುಕಟ್ಟೆ", state: "ರಾಜ್ಯ", district: "ಜಿಲ್ಲೆ", market: "ಮಾರುಕಟ್ಟೆ (APMC)", chooseDistrict: "ಜಿಲ್ಲೆ ಆಯ್ಕೆಮಾಡಿ", chooseMarket: "ಮಾರುಕಟ್ಟೆ ಆಯ್ಕೆಮಾಡಿ",
    search: "ಬೆಳೆ ಹುಡುಕಿ (ಕನ್ನಡ ಅಥವಾ English)", all: "ಎಲ್ಲಾ", notUpdated: "ಇನ್ನೂ ನವೀಕರಿಸಿಲ್ಲ", old: "ಹಳೆಯ ಬೆಲೆ", offline: "ಆಫ್‌ಲೈನ್", min: "ಕನಿಷ್ಠ", max: "ಗರಿಷ್ಠ",
    modal: "ಸಾಮಾನ್ಯ", updated: "ನವೀಕರಿಸಲಾಗಿದೆ", ago: "ಹಿಂದೆ", justNow: "ಈಗಷ್ಟೇ", empty: "ತೋರಿಸಲು ಬೆಳೆಗಳಿಲ್ಲ.", pick: "ಬೆಲೆ ನೋಡಲು ಜಿಲ್ಲೆ ಮತ್ತು ಮಾರುಕಟ್ಟೆ ಆಯ್ಕೆಮಾಡಿ.",
    note: "ಬೆಲೆಗಳನ್ನು ಆಗ್ರೋ AI ಸಿಬ್ಬಂದಿ ಸಂಗ್ರಹಿಸುತ್ತಾರೆ; ನಿಜವಾದ ಮಾರುಕಟ್ಟೆ ಬೆಲೆಗಿಂತ ಭಿನ್ನವಾಗಿರಬಹುದು. ಮಾರುವ ಮೊದಲು ಖಚಿತಪಡಿಸಿಕೊಳ್ಳಿ.",
    live: "ತಾನಾಗಿ ನವೀಕರಿಸುತ್ತದೆ", loadFail: "ಬೆಲೆಗಳನ್ನು ಲೋಡ್ ಮಾಡಲಾಗಲಿಲ್ಲ.", lastLoaded: "ಕೊನೆಯ ಬಾರಿ ಲೋಡ್", priceDate: "ಬೆಲೆಯ ದಿನಾಂಕ", up: "ಏರಿಕೆ", down: "ಇಳಿಕೆ", flat: "ಸ್ಥಿರ", refresh: "ರಿಫ್ರೆಶ್",
  },
};

const CACHE_CAT = "agro_mandi_catalogue_v1";
const CACHE_PRICES = "agro_mandi_prices_v1:";
const SEL = "agro_mandi_selection_v1";
const POLL_MS = 30000;

function readCache<T>(key: string): T | null {
  try { const raw = localStorage.getItem(key); return raw ? (JSON.parse(raw) as T) : null; } catch { return null; }
}
function writeCache(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage full: live data still shows */ }
}

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(apiUrl(path), { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<T>;
}

function Sparkline({ series, trend }: { series: { modal: number }[]; trend: Item["trend"] }) {
  const vals = series.map((s) => s.modal);
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  const pts = vals.map((v, i) => `${(i / (vals.length - 1)) * 60},${18 - ((v - lo) / span) * 16}`).join(" ");
  const color = trend === "up" ? "#1F4D2B" : trend === "down" ? "#B3261E" : "#6b7280";
  return <svg width="64" height="20" viewBox="0 0 60 20" role="img" aria-label="Price history chart"><polyline fill="none" stroke={color} strokeWidth="2" points={pts} /></svg>;
}

export default function Market() {
  const { language, profile } = useApp();
  const kn = language === "kn";
  const t = kn ? T.kn : T.en;
  const [cat, setCat] = useState<Catalogue | null>(() => readCache<Catalogue>(CACHE_CAT));
  const saved = useMemo(() => readCache<{ state?: string; district?: string; marketId?: string }>(SEL) || {}, []);
  const [state, setState] = useState(saved.state || profile?.state || "Karnataka");
  const [district, setDistrict] = useState(saved.district || "");
  const [marketId, setMarketId] = useState(saved.marketId || "");
  const [data, setData] = useState<MarketData | null>(() => (saved.marketId ? readCache<MarketData>(CACHE_PRICES + saved.marketId) : null));
  const [loadedAt, setLoadedAt] = useState<string | null>(data?.generated_at || null);
  const [offline, setOffline] = useState(false);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [, tick] = useState(0);
  const version = useRef<string>("");

  useEffect(() => {
    getJson<Catalogue>(`/api/markets/live/catalogue`).then((c) => { setCat(c); writeCache(CACHE_CAT, c); setOffline(false); }).catch(() => setOffline(true));
  }, []);

  const states = cat?.states || [];
  useEffect(() => { if (cat && states.length && !states.includes(state)) setState(states.includes("Karnataka") ? "Karnataka" : states[0]); }, [cat]);   // eslint-disable-line react-hooks/exhaustive-deps
  const districts = useMemo(() => Array.from(new Set((cat?.markets || []).filter((m) => m.state === state).map((m) => m.district))).sort(), [cat, state]);
  const markets = useMemo(() => (cat?.markets || []).filter((m) => m.state === state && m.district === district), [cat, state, district]);

  useEffect(() => { writeCache(SEL, { state, district, marketId }); }, [state, district, marketId]);

  const load = useCallback(async () => {
    if (!marketId) return;
    try {
      const d = await getJson<MarketData>(`/api/markets/live/prices?market_id=${encodeURIComponent(marketId)}`);
      setData(d); version.current = d.version; setLoadedAt(d.generated_at); setOffline(false); setError("");
      writeCache(CACHE_PRICES + marketId, d);
    } catch {
      const cached = readCache<MarketData>(CACHE_PRICES + marketId);
      if (cached) { setData(cached); setLoadedAt(cached.generated_at); }
      setOffline(true); setError(cached ? "" : t.loadFail);
    }
  }, [marketId, t.loadFail]);

  useEffect(() => { setData(marketId ? readCache<MarketData>(CACHE_PRICES + marketId) : null); version.current = ""; load(); }, [marketId]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Live update: ask only for the small change token; reload the prices when it moves.
  useEffect(() => {
    if (!marketId) return;
    let stop = false;
    const check = async () => {
      if (stop || document.visibilityState !== "visible") return;
      try {
        const v = await getJson<{ version: string }>(`/api/markets/live/version?market_id=${encodeURIComponent(marketId)}`);
        setOffline(false);
        if (version.current && v.version !== version.current) await load();
        else if (!version.current) version.current = v.version;
      } catch { setOffline(true); }
      tick((n) => n + 1);   // keeps "Updated 5 min ago" fresh
    };
    const timer = window.setInterval(check, POLL_MS);
    const onShow = () => { if (document.visibilityState === "visible") { load(); } };
    const onOnline = () => load();
    document.addEventListener("visibilitychange", onShow);
    window.addEventListener("online", onOnline);
    return () => { stop = true; window.clearInterval(timer); document.removeEventListener("visibilitychange", onShow); window.removeEventListener("online", onOnline); };
  }, [marketId, load]);

  const ago = (iso: string | null) => {
    if (!iso) return "";
    const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
    if (mins < 1) return t.justNow;
    const span = mins < 60 ? `${mins} ${kn ? "ನಿಮಿಷ" : "min"}` : mins < 1440 ? `${Math.round(mins / 60)} ${kn ? "ಗಂಟೆ" : "h"}` : `${Math.round(mins / 1440)} ${kn ? "ದಿನ" : "d"}`;
    return `${span} ${t.ago}`;
  };

  const needle = q.trim().toLowerCase();
  const items = (data?.items || []).filter((i) => (!category || i.category === category) && (!needle || i.name.toLowerCase().includes(needle) || (i.name_kn || "").toLowerCase().includes(needle)));
  const cats = Array.from(new Set((data?.items || []).map((i) => i.category).filter(Boolean))) as string[];
  const marketName = data ? (kn && data.market.name_kn ? data.market.name_kn : data.market.name) : "";

  return (
    <div className="flex flex-col gap-3.5 p-4 lg:p-8">
      <PageHeader title={t.title} />

      <div className="grid grid-cols-2 gap-2.5">
        <label className="col-span-2 sm:col-span-1">
          <span className="mb-1 block text-[11px] font-bold uppercase tracking-wide text-ink-soft">{t.state}</span>
          <select value={state} onChange={(e) => { setState(e.target.value); setDistrict(""); setMarketId(""); }} className="field">
            {(states.length ? states : [state]).map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="col-span-2 sm:col-span-1">
          <span className="mb-1 block text-[11px] font-bold uppercase tracking-wide text-ink-soft">{t.district}</span>
          <select value={district} onChange={(e) => { setDistrict(e.target.value); setMarketId(""); }} className="field">
            <option value="">{t.chooseDistrict}</option>{districts.map((d) => <option key={d}>{d}</option>)}
          </select>
        </label>
        <label className="col-span-2">
          <span className="mb-1 block text-[11px] font-bold uppercase tracking-wide text-ink-soft">{t.market}</span>
          <select value={marketId} onChange={(e) => setMarketId(e.target.value)} disabled={!district} className="field">
            <option value="">{t.chooseMarket}</option>{markets.map((m) => <option key={m.id} value={m.id}>{kn && m.name_kn ? m.name_kn : m.name}</option>)}
          </select>
        </label>
      </div>

      {!marketId && <p className="text-sm text-ink-soft">{t.pick}</p>}

      {marketId && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold text-forest">{marketName}</span>
            {offline ? <span className="rounded-full bg-saffron-pale px-2.5 py-1 font-bold">{t.offline}{loadedAt ? ` · ${t.lastLoaded} ${new Date(loadedAt).toLocaleString()}` : ""}</span>
              : <span className="rounded-full bg-leaf-pale px-2.5 py-1 font-semibold text-forest">● {t.live}</span>}
            <button onClick={load} className="pill !min-h-9 !px-3">{t.refresh}</button>
          </div>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t.search} className="field" aria-label={t.search} />
          {cats.length > 1 && (
            <div className="flex gap-2 overflow-x-auto pb-1" role="group" aria-label="Category">
              {["", ...cats].map((c) => (
                <button key={c || "all"} onClick={() => setCategory(c)} aria-pressed={category === c}
                  className={`pill capitalize ${category === c ? "!border-forest !bg-leaf-pale !text-forest" : ""}`}>{c ? (kn ? CAT_KN[c] || c : c) : t.all}</button>
              ))}
            </div>
          )}
          {error && <p className="text-sm text-red-700">{error}</p>}
          {data && items.length === 0 && <p className="text-sm text-ink-soft">{t.empty}</p>}
          <div className="flex flex-col gap-2.5">
            {items.map((i) => (
              <article key={i.name} className={`card ${i.price && i.old ? "opacity-80" : ""}`}>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="break-words font-semibold text-forest">{kn && i.name_kn ? i.name_kn : i.name}</div>
                    {kn && i.name_kn && <div className="text-xs text-ink-soft">{i.name}</div>}
                  </div>
                  {i.price && i.old && <span className="shrink-0 rounded-full bg-saffron-pale px-2.5 py-1 text-[11px] font-bold">{t.old}</span>}
                </div>
                {i.price ? (
                  <>
                    <div className="mt-1.5 flex items-end justify-between gap-2">
                      <div>
                        <div className="text-xs text-ink-soft">{t.modal}</div>
                        <div className="font-display text-2xl font-bold text-saffron">₹{i.price.modal.toLocaleString("en-IN")} <span className="text-sm font-semibold text-ink-soft">/ {i.price.unit}</span></div>
                      </div>
                      {i.series.length >= 2 && i.trend && (
                        <div className="text-right text-[11px] font-semibold">
                          <Sparkline series={i.series} trend={i.trend} />
                          <div className={i.trend === "up" ? "text-forest" : i.trend === "down" ? "text-red-700" : "text-ink-soft"}>
                            {i.trend === "up" ? "▲" : i.trend === "down" ? "▼" : "▬"} {t[i.trend]}{i.trend !== "flat" && i.trend_pct != null ? ` ${Math.abs(i.trend_pct)}%` : ""}
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="mt-1 text-xs text-ink-soft">{t.min} ₹{i.price.min.toLocaleString("en-IN")} · {t.max} ₹{i.price.max.toLocaleString("en-IN")}</div>
                    <div className="text-[11px] text-ink-soft">{t.priceDate}: {i.price.date} · {t.updated} {ago(i.price.updated_at)}</div>
                  </>
                ) : (
                  <div className="mt-1.5 text-sm font-semibold text-ink-soft">{t.notUpdated}</div>
                )}
              </article>
            ))}
          </div>
        </>
      )}

      <p className="rounded-xl bg-cream p-3 text-xs text-ink-soft">{t.note}</p>
    </div>
  );
}
