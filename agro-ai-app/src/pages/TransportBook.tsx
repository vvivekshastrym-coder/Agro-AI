import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useApp } from "../lib/AppContext";
import { LgConfig, LogisticsError, lg, rupees } from "../lib/logisticsApi";
import { LgKey, useLg } from "../lib/logisticsText";
import { Pin, Suggestion, maps } from "../lib/mapsApi";

type Quote = {
  booking_fee_paise: number | null;
  needs_staff_review?: boolean;
  fee_distance_km?: number;
  gst_paise?: number | null;
  cancellation_charge_paise?: number;
  discount_paise?: number;
  pickup_free_wait_minutes?: number;
  quote: { total_paise: number; distance_km: number } | null;
  cancellation_rules: LgConfig["cancellation_rules"];
};
type Placed = { id: string; ref: string; status: string };

const GOODS: LgKey[] = ["vegetables", "fruits", "grain", "other"];
const UNITS: Record<"kg" | "quintal" | "tonne", number> = { kg: 1, quintal: 100, tonne: 1000 };
const label = "text-sm font-semibold";
// Shown when the Super Admin opens the whole state (district "*").
const KARNATAKA_DISTRICTS = ["Bagalkote", "Ballari", "Belagavi", "Bengaluru Rural", "Bengaluru South", "Bengaluru Urban",
  "Bidar", "Chamarajanagar", "Chikkaballapura", "Chikkamagaluru", "Chitradurga", "Dakshina Kannada", "Davanagere",
  "Dharwad", "Gadag", "Hassan", "Haveri", "Kalaburagi", "Kodagu", "Kolar", "Koppal", "Mandya", "Mysuru", "Raichur",
  "Shivamogga", "Tumakuru", "Udupi", "Uttara Kannada", "Vijayanagara", "Vijayapura", "Yadgir"];

/** The four booking steps: vehicle, details, fare, confirmation. */
export default function TransportBook() {
  const navigate = useNavigate();
  const passed = (useLocation().state || {}) as { village?: string; drop?: string; vehicle?: string };
  const { profile } = useApp();
  const { t, hint, when } = useLg();
  const [cfg, setCfg] = useState<LgConfig | null>(null);
  const [step, setStep] = useState(1);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({
    vehicle_type: passed.vehicle || "", pickup_state: "", pickup_district: "",
    pickup_village: passed.village || "", pickup_taluk: "", pickup_pincode: "", pickup_landmark: "",
    drop_name: passed.drop || "", pickup_contact: "", drop_contact: "", goods: "" as LgKey | "", other: "",
    amount: "", unit: "kg" as keyof typeof UNITS, pickup_window_start: "", distance_km: "", perishable: false, notes: "",
  });
  const [method, setMethod] = useState<"cash" | "upi">("cash");
  const [quote, setQuote] = useState<Quote | null>(null);
  const [placed, setPlaced] = useState<Placed | null>(null);
  const [position, setPosition] = useState<{ lat: number; lng: number } | null>(null);
  const [locationMsg, setLocationMsg] = useState("");
  const [savePin, setSavePin] = useState(false);
  const [pins, setPins] = useState<Pin[]>([]);
  const [pinId, setPinId] = useState("");
  const [searchOn, setSearchOn] = useState(false);
  const [typed, setTyped] = useState("");
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [searchFailed, setSearchFailed] = useState(false);

  useEffect(() => {
    lg.get<LgConfig>("/config").then((c) => {
      if (!c.booking_enabled) return navigate("/coming-soon/logistics", { replace: true });
      setCfg(c);
      const home = c.open_districts.find((d) => d.district === profile?.district) || (c.open_districts.length === 1 ? c.open_districts[0] : null);
      if (home) setF((v) => ({ ...v, pickup_state: home.state, pickup_district: home.district }));
    }).catch((e) => setError(e?.message || t("loadFail")));
    maps.addressSearchOn().then(setSearchOn);
    maps.pins().then(setPins).catch(() => setPins([]));
  }, [navigate, profile?.district]);

  // Look up only what the farmer types, after a pause, to keep the number of paid calls low.
  useEffect(() => {
    if (!searchOn || typed.trim().length < 3) { setSuggestions([]); return; }
    let stale = false;
    const timer = setTimeout(async () => {
      const res = await maps.autocomplete(typed.trim()).catch(() => null);
      if (stale) return;
      setSearchFailed(!res?.available);
      setSuggestions(res?.available ? res.suggestions : []);
    }, 600);
    return () => { stale = true; clearTimeout(timer); };
  }, [typed, searchOn]);

  useEffect(() => { window.scrollTo(0, 0); setError(""); }, [step]);

  const set = (k: keyof typeof f) => (e: any) =>
    setF((v) => ({ ...v, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const weight = Math.round(Number(f.amount) * UNITS[f.unit]);
  const goods = f.goods === "other" ? f.other.trim() : f.goods ? t(f.goods) : "";
  // Only listed villages can book, so the farmer picks one instead of guessing its spelling.
  const districts = (cfg?.open_districts || []).flatMap((d) =>
    d.district === "*" && d.state === "Karnataka" ? KARNATAKA_DISTRICTS.map((district) => ({ state: d.state, district })) : [d]);
  const villages = (cfg?.open_villages || []).filter((v) => v.district === f.pickup_district && v.state === f.pickup_state);
  const listed = villages.some((v) => v.village === f.pickup_village);
  const anyVillage = !!cfg?.any_village;
  const ready = !!f.pickup_district && (anyVillage || listed) && f.pickup_village.trim().length >= 2 && f.drop_name.trim().length >= 2 &&
    goods.length >= 2 && weight >= 1 && Number(f.distance_km) > 0;   // the distance is needed for the booking fee
  const vehicle = cfg?.vehicle_types.find((v) => v.key === f.vehicle_type);

  function locate() {
    if (!navigator.geolocation) return setLocationMsg(t("locationDenied"));
    navigator.geolocation.getCurrentPosition(
      (p) => { setPosition({ lat: p.coords.latitude, lng: p.coords.longitude }); setPinId(""); setLocationMsg(t("locationAdded")); },
      () => setLocationMsg(t("locationDenied")), { timeout: 8000, maximumAge: 120000 });
  }

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e: any) {
      setError(e instanceof LogisticsError ? e.message : t("saveFail"));
    } finally {
      setBusy(false);
    }
  }

  const base = () => ({
    pickup_state: f.pickup_state, pickup_district: f.pickup_district, pickup_village: f.pickup_village.trim(),
    vehicle_type: f.vehicle_type, weight_kg: weight,
    distance_km: Number(f.distance_km),
  });

  const seeFare = () => run(async () => {
    setQuote(await lg.post<Quote>("/quote", base()));
    setStep(3);
  });

  const confirm = () => run(async () => {
    const body: Record<string, any> = { ...base(), drop_name: f.drop_name.trim(), goods, perishable: f.perishable, payment_method: method };
    for (const k of ["pickup_taluk", "pickup_pincode", "pickup_landmark", "pickup_contact", "drop_contact", "notes"] as const)
      if (f[k].trim()) body[k] = f[k].trim();
    if (f.pickup_window_start) body.pickup_window_start = new Date(f.pickup_window_start).toISOString();
    const saved = pins.find((p) => p.id === pinId);
    const point = saved ? { lat: saved.lat, lng: saved.lng } : position;
    if (point) { body.pickup_lat = point.lat; body.pickup_lng = point.lng; }
    const booking = await lg.post<Placed>("/bookings", body);
    // Saving the point is optional: a failure here must not undo the booking.
    if (savePin && position && !saved) await maps.savePin(body.pickup_village, position.lat, position.lng).catch(() => undefined);
    setPlaced(booking);
    setStep(4);
  });

  const stepName: LgKey[] = ["vehicle", "details", "fare"];
  const title: LgKey[] = ["chooseVehicle", "bookingDetails", "fareEstimate", "bookingPlaced"];

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-3 p-4 lg:py-8">
      {step < 4 && (
        <div className="flex items-center gap-3">
          {step === 1 ? <PageHeader title={t(title[0])} /> : (
            <>
              <button onClick={() => setStep(step - 1)} aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-line bg-white">
                <Icon name="chevron" className="rotate-180" />
              </button>
              <h1 className="font-display text-lg font-bold">{t(title[step - 1])}</h1>
            </>
          )}
        </div>
      )}
      {step < 4 && <p className="text-xs text-ink-soft">{t("step", { n: step, name: t(stepName[step - 1]) })}</p>}
      {error && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {!cfg && !error && <div className="h-40 animate-pulse rounded-3xl bg-white" />}

      {cfg && step === 1 && (
        <>
          <div role="radiogroup" aria-label={t("chooseVehicle")} className="flex flex-col gap-2">
            {cfg.vehicle_types.map((v) => {
              const on = f.vehicle_type === v.key;
              return (
                <button key={v.key} role="radio" aria-checked={on} disabled={v.bookable === false} onClick={() => setF((x) => ({ ...x, vehicle_type: v.key }))}
                  className={`flex min-h-[64px] items-center gap-3 disabled:opacity-50 rounded-[14px] border px-3.5 py-2 text-left ${on ? "border-[1.5px] border-forest bg-leaf-pale/50" : "border-line bg-white"}`}>
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-saffron-pale text-forest"><Icon name="truck" size={22} /></span>
                  <span className="flex-1">
                    <span className="block text-sm font-semibold">{v.label}</span>
                    <span className="text-xs text-ink-soft">{v.bookable === false ? t("notBookable") : hint(v.key)}</span>
                  </span>
                  {on && <Icon name="check" className="text-forest" />}
                </button>
              );
            })}
          </div>
          <button className="btn-primary" disabled={!vehicle} onClick={() => setStep(2)}>{t("continue")}</button>
        </>
      )}

      {cfg && step === 2 && (
        <>
          <p className={label}>{t("pickupPlace")}</p>
          <select aria-label={t("district")} className="field" value={`${f.pickup_state}|${f.pickup_district}`}
            onChange={(e) => { const [s, d] = e.target.value.split("|"); setF((v) => ({ ...v, pickup_state: s, pickup_district: d })); }}>
            <option value="|">{t("district")}: {t("choose")}</option>
            {districts.map((d) => <option key={d.state + d.district} value={`${d.state}|${d.district}`}>{d.district}, {d.state}</option>)}
          </select>
          {anyVillage ? (
            <>
              <input className="field" list="open-villages" aria-label={t("village")} placeholder={t("village")} maxLength={120}
                value={f.pickup_village} onChange={set("pickup_village")} />
              <datalist id="open-villages">{villages.map((v) => <option key={v.village} value={v.village} />)}</datalist>
            </>
          ) : (
          <select aria-label={t("village")} className="field" value={listed ? f.pickup_village : ""}
            onChange={(e) => {
              const v = villages.find((x) => x.village === e.target.value);
              setF((cur) => ({ ...cur, pickup_village: v?.village || "", pickup_taluk: v?.taluk || cur.pickup_taluk }));
            }}>
            <option value="">{t("village")}</option>
            {villages.map((v) => <option key={v.village} value={v.village}>{v.village}{v.taluk ? `, ${v.taluk}` : ""}</option>)}
          </select>
          )}
          {suggestions.length > 0 && (
            <div className="-mt-1 overflow-hidden rounded-[14px] border border-line bg-white">
              {suggestions.map((s) => (
                <button key={s.place_id} className="block min-h-11 w-full border-b border-line px-3.5 py-2 text-left text-sm"
                  onClick={() => { setF((v) => ({ ...v, pickup_village: (s.main_text || s.text.split(",")[0]).trim() })); setTyped(""); setSuggestions([]); }}>
                  {s.text}
                </button>
              ))}
              <p translate="no" className="px-3.5 py-1.5 text-right text-xs text-[#5E5E5E]">Google Maps</p>
            </div>
          )}
          {searchFailed && <p className="text-xs text-ink-soft">{t("noSuggest")}</p>}
          <input className="field" placeholder={t("taluk")} value={f.pickup_taluk} onChange={set("pickup_taluk")} />
          <input className="field" placeholder={t("landmark")} value={f.pickup_landmark} onChange={set("pickup_landmark")} />
          <input className="field" placeholder={t("pincode")} inputMode="numeric" maxLength={6} value={f.pickup_pincode} onChange={set("pickup_pincode")} />
          <button className="pill self-start !text-forest" onClick={locate}><Icon name="pin" size={18} /> {t("useLocation")}</button>
          <p className="text-xs text-ink-soft">{locationMsg || t("locationWhy")}</p>
          {position && !pinId && (
            <label className="flex min-h-11 items-center gap-2 text-sm">
              <input type="checkbox" checked={savePin} onChange={(e) => setSavePin(e.target.checked)} /> {t("savePoint")}
            </label>
          )}
          {pins.length > 0 && (
            <div className="flex items-center gap-2">
              <select aria-label={t("savedPoint")} className="field min-w-0 flex-1" value={pinId} onChange={(e) => setPinId(e.target.value)}>
                <option value="">{t("savedPoint")}</option>
                {pins.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
              </select>
              {pinId && (
                <button className="pill" onClick={() => run(async () => { await maps.deletePin(pinId); setPins((l) => l.filter((p) => p.id !== pinId)); setPinId(""); })}>
                  {t("remove")}
                </button>
              )}
            </div>
          )}
          <p className={label}>{t("dropPlace")}</p>
          <input className="field" aria-label={t("dropPlace")} value={f.drop_name} onChange={set("drop_name")} />
          <input className="field" placeholder={t("pickupContact")} maxLength={120} value={f.pickup_contact} onChange={set("pickup_contact")} />
          <input className="field" placeholder={t("dropContact")} maxLength={120} value={f.drop_contact} onChange={set("drop_contact")} />
          <p className={label}>{t("sending")}</p>
          <div className="flex flex-wrap gap-2">
            {GOODS.map((g) => (
              <button key={g} aria-pressed={f.goods === g} onClick={() => setF((v) => ({ ...v, goods: g }))}
                className={`pill ${f.goods === g ? "!border-forest !bg-forest !text-white" : ""}`}>{t(g)}</button>
            ))}
          </div>
          {f.goods === "other" && <input className="field" placeholder={t("whatGoods")} maxLength={120} value={f.other} onChange={set("other")} />}
          <div className="flex gap-2">
            <input className="field min-w-0 flex-1" placeholder={t("loadAmount")} inputMode="decimal" value={f.amount} onChange={set("amount")} />
            <select aria-label={t("unit")} className="field !w-32" value={f.unit} onChange={set("unit")}>
              {(Object.keys(UNITS) as (keyof typeof UNITS)[]).map((u) => <option key={u} value={u}>{t(u)}</option>)}
            </select>
          </div>
          <label className={label} htmlFor="when">{t("pickupDate")}</label>
          <input id="when" className="field" type="datetime-local" value={f.pickup_window_start} onChange={set("pickup_window_start")} />
          <input className="field" placeholder={t("distance")} aria-label={t("distance")} inputMode="decimal" value={f.distance_km} onChange={set("distance_km")} />
          {!(Number(f.distance_km) > 0) && <p className="text-xs text-ink-soft">{t("distanceRequired")}</p>}
          <label className="flex min-h-11 items-center gap-2 text-sm">
            <input type="checkbox" checked={f.perishable} onChange={set("perishable")} /> {t("perishable")}
          </label>
          <textarea className="field py-3" placeholder={t("notes")} maxLength={500} value={f.notes} onChange={set("notes")} />
          <button className="btn-primary" disabled={!ready || busy} onClick={seeFare}>{t("seeFare")}</button>
        </>
      )}

      {cfg && step === 3 && quote && (
        <>
          <div className="rounded-[18px] bg-forest p-4 text-cream">
            <p className="text-sm">{vehicle?.label}</p>
            {quote.quote ? (
              <>
                <p className="mt-1 font-display text-4xl font-bold">{rupees(quote.quote.total_paise)}</p>
                <p className="text-xs opacity-90">{t("approxFare")} · {t("kmEntered", { km: quote.quote.distance_km })}</p>
              </>
            ) : <p className="mt-1 text-sm">{t("noEstimate")}</p>}
          </div>
          <div className="card flex flex-col gap-3">
            <div>
              <div className="flex justify-between gap-3 text-sm font-semibold">
                <span>{t("payNow")}</span>
                <span>{quote.needs_staff_review || quote.booking_fee_paise == null ? "—" : rupees(quote.booking_fee_paise)}</span>
              </div>
              {quote.needs_staff_review
                ? <p className="text-xs text-ink-soft">{t("staffReviewFare", { km: String(cfg.fee_cap_km ?? 50) })}</p>
                : <>
                    <p className="text-xs text-ink-soft">{t("feeForKm", { km: String(quote.fee_distance_km ?? "") })}</p>
                    {quote.gst_paise ? <p className="text-xs text-ink-soft">{t("feeGst", { amount: rupees(quote.gst_paise) })}</p> : null}
                    <p className="text-xs text-ink-soft">{t("payNowHow")}</p>
                  </>}
              <p className="text-xs text-ink-soft">{t("tollNote")}</p>
            </div>
            <div className="border-t border-line pt-3">
              <div className="flex justify-between gap-3 text-sm font-semibold"><span>{t("payDriver")}</span><span>{quote.quote ? rupees(quote.quote.total_paise - (quote.discount_paise ?? 0)) : t("atPickup")}</span></div>
              {!!quote.discount_paise && <p className="text-xs font-semibold text-forest">{t("firstOffer", { amount: rupees(quote.discount_paise) })}</p>}
              <p className="text-xs text-ink-soft">{t("rateNote")}</p>
            </div>
          </div>
          <p className={label}>{t("payBy")}</p>
          <div className="grid grid-cols-2 gap-2">
            {(["cash", "upi"] as const).map((m) => (
              <button key={m} aria-pressed={method === m} onClick={() => setMethod(m)}
                className={`min-h-12 rounded-[14px] border text-sm font-semibold ${method === m ? "border-forest bg-forest text-white" : "border-line bg-white"}`}>{t(m)}</button>
            ))}
          </div>
          <div className="card flex flex-col gap-1 text-sm" aria-label={t("refundTitle")}>
            <p className="font-semibold">{t("refundTitle")}</p>
            <ul className="list-disc pl-5 text-ink-soft">
              <li>{t("refundBefore")}</li>
              <li>{t("refundNoDriver")}</li>
              <li>{t("refundAccepted", { charge: rupees(quote.cancellation_charge_paise ?? 0) })}</li>
              <li>{t("refundDriver")}</li>
              <li>{t("refundPickup")}</li>
              {!!quote.pickup_free_wait_minutes && <li>{t("freeWait", { minutes: String(quote.pickup_free_wait_minutes) })}</li>}
              {quote.cancellation_rules.farmer_no_show?.fee === "keep" && <li>{t("noShowKept")}</li>}
            </ul>
            <p className="text-xs text-ink-soft">{t("refundApproval")}</p>
          </div>
          <button className="btn-primary" disabled={busy} onClick={confirm}>{t("confirmBooking")}</button>
        </>
      )}

      {step === 4 && placed && quote && (
        <>
          <div className="mt-6 flex flex-col items-center gap-2 text-center">
            <span className="flex h-16 w-16 items-center justify-center rounded-full bg-leaf-pale text-forest"><Icon name="check" size={32} /></span>
            <h1 className="page-title">{t("bookingPlaced")}</h1>
            <p className="text-sm text-ink-soft">
              {placed.status === "staff_review" ? t("staffReviewPlaced") : placed.status === "awaiting_fee" ? t("payToConfirm") : t("findingNear", { village: f.pickup_village })}
            </p>
          </div>
          <dl className="card flex flex-col gap-2 text-sm">
            {([["bookingId", placed.ref], ["pickup", f.pickup_village], ["drop", f.drop_name], ["vehicle", vehicle?.label || ""],
              ["when", f.pickup_window_start ? when(f.pickup_window_start) : t("anyTime")],
              ["bookingFee", quote.booking_fee_paise == null ? "—" : rupees(quote.booking_fee_paise)],
              ["fare", quote.quote ? `${rupees(quote.quote.total_paise)} · ${t(method)}` : t("atPickup")]] as [LgKey, string][]).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3"><dt className="text-ink-soft">{t(k)}</dt><dd className="text-right font-semibold">{v}</dd></div>
            ))}
          </dl>
          <button className="btn-primary" onClick={() => navigate(`/transport/${placed.id}`, { replace: true })}>{t("seeStatus")}</button>
          <button className="btn-outline" onClick={() => navigate("/transport", { replace: true })}>{t("backLogistics")}</button>
        </>
      )}
    </div>
  );
}
