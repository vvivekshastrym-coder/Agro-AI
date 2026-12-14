import { PageHeader } from "../components/PageHeader";
import { useEffect, useState } from "react";
import { mandiPrice } from "../lib/ai";
import { useApp } from "../lib/AppContext";

const CROPS = ["Ragi", "Wheat", "Paddy", "Maize", "Tomato", "Onion", "Sugarcane", "Cotton"];
const STATES = ["Karnataka", "Maharashtra", "Punjab", "Uttar Pradesh", "Tamil Nadu", "Andhra Pradesh"];

export default function Market() {
  const { language, profile, crops } = useApp();

  // Mandi defaults to the first saved crop and state from profile
  const initialCrop = crops.length > 0 ? crops[0].crop_name : CROPS[0];
  const initialState = profile?.state || STATES[0];

  const [crop, setCrop] = useState(initialCrop);
  const [state, setState] = useState(initialState);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<Awaited<ReturnType<typeof mandiPrice>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [district, setDistrict] = useState("");
  const [marketSearch, setMarketSearch] = useState("");

  // Sync state & crop when profile/crops become available
  useEffect(() => {
    if (crops.length > 0 && !crops.some((c) => c.crop_name.toLowerCase() === crop.toLowerCase())) {
      setCrop(crops[0].crop_name);
    }
  }, [crops]);

  useEffect(() => {
    if (profile?.state && profile.state !== state) {
      setState(profile.state);
    }
  }, [profile?.state]);

  async function getForecast() {
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const res = await mandiPrice(crop, state, language);
      setResult(res);
    } catch {
      setError("Could not retrieve market data. Check your connection and retry.");
    } finally {
      setLoading(false);
    }
  }

  // Pre-load forecast on mount
  useEffect(() => {
    getForecast();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [crop, state]);

  // Combine default crops with user's saved crops
  const allCrops = Array.from(new Set([...crops.map((c) => c.crop_name), ...CROPS]));
  const allStates = Array.from(new Set([profile?.state, ...STATES].filter(Boolean) as string[]));

  return (
    <div className="flex flex-col gap-3.5 p-4 lg:p-8">
      <div>
        <PageHeader title="Mandi Market" />
        <p className="mt-3 text-sm text-ink-soft">Government market reports, and prices entered by the Agro AI team (each price says which). Old prices are greyed.</p>
      </div>

      <div className="flex flex-col gap-3">
        <div className="flex gap-2">
          <button onClick={getForecast} disabled={loading} className="pill !border-forest !text-forest">{loading ? "Loading prices…" : "Refresh"}</button>
        </div>
        <div className="grid grid-cols-2 gap-2.5">
          {[
            { label: "State", value: state, set: setState, options: allStates.map((s) => [s, s]) },
            { label: "District", value: district, set: setDistrict, options: [["", "All districts"], ...["Mandya", "Mysuru", "Bengaluru Urban", "Maddur", "Nagamangala", "Pandavapura"].map((d) => [d, d])] },
            { label: "Commodity / crop", value: crop, set: setCrop, options: allCrops.map((c) => [c, c]) }
          ].map((f) => (
            <label key={f.label} className={f.label.startsWith("Commodity") ? "col-span-2" : ""}>
              <span className="mb-1 block text-[11px] font-bold uppercase tracking-wide text-ink-soft">{f.label}</span>
              <select value={f.value} onChange={(e) => f.set(e.target.value)} className="field">
                {f.options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
              </select>
            </label>
          ))}
        </div>
        <input value={marketSearch} onChange={(e) => setMarketSearch(e.target.value)} placeholder="Search APMC market" className="field" />
        {error && <div className="text-sm text-red-700">{error}</div>}

        {result && (
          <div>
            {result.available ? <div className="space-y-3">
              <div className="text-xs text-ink-soft">Source: {result.source || "Verified market source"} · Latest report: {result.latest_observation_date || "date unavailable"}</div>
              {result.records.filter((r) => (!district || `${r.district} ${r.market_name}`.toLowerCase().includes(district.toLowerCase())) && (!marketSearch || r.market_name.toLowerCase().includes(marketSearch.toLowerCase()))).map((r) => <article key={r.id} className={`card ${r.metadata?.stale ? "opacity-60 grayscale" : ""}`}>
                <div className="flex justify-between gap-3"><div><div className="font-semibold text-forest">{r.commodity}</div><div className="text-xs text-ink-soft">{r.market_name}, {r.district}</div></div><span className="text-[10px] rounded-full bg-leaf-pale px-2 py-1 h-fit">{r.metadata?.freshness || "UNKNOWN"}</span></div>
                <div className="mt-2 text-lg font-bold text-saffron">₹{r.modal_price.toLocaleString("en-IN")} / {r.unit}</div>
                <div className="text-xs text-ink-soft">Min ₹{r.min_price.toLocaleString("en-IN")} · Max ₹{r.max_price.toLocaleString("en-IN")} · Report date {r.price_date || "unknown"}</div>
                {r.metadata?.stale && <div className="text-[11px] font-semibold text-ink-soft">Old price: reported {r.price_date || "on an unknown date"}, not today's rate</div>}
                <div className="text-[10px] text-ink-soft">{r.metadata?.label || r.metadata?.source || "Verified market source"} · Retrieved {r.metadata?.retrieved_at ? new Date(r.metadata.retrieved_at).toLocaleString() : "time unavailable"}</div>
              </article>)}
              <p className="text-xs text-ink-soft">Older rows show reporting history. No unpublished price is estimated.</p>
            </div> : <p className="text-sm text-ink-soft">{result.message || "No verified report is available for this selection."}</p>}
          </div>
        )}
      </div>
    </div>
  );
}
