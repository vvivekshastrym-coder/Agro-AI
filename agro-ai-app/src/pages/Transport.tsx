import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { LgConfig, LogisticsError, STATUS_LABEL, lg } from "../lib/logisticsApi";
import { Pin, Suggestion, maps } from "../lib/mapsApi";

type Row = { id: string; ref: string; status: string; drop: string; village: string; created_at: string };

const CANCEL_LABEL: Record<string, string> = {
  farmer_cancel: "You cancel", farmer_no_show: "You are not at the field", driver_cancel: "Driver cancels",
  driver_no_show: "Driver does not come", admin_cancel: "Agro AI cancels",
};

const field = "field py-3";

/** Transport booking for farmers (app only). Opens the Coming-soon screen until the owner switches booking on. */
export default function Transport() {
  const navigate = useNavigate();
  const [cfg, setCfg] = useState<LgConfig | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [tab, setTab] = useState<"book" | "mine">("mine");
  const [isDriver, setIsDriver] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    pickup_state: "", pickup_district: "", pickup_village: "", pickup_taluk: "", pickup_pincode: "", pickup_landmark: "",
    drop_name: "", drop_address: "", goods: "", weight_kg: "", vehicle_type: "", distance_km: "", perishable: false,
    pickup_window_start: "", notes: "",
  });
  const [usePhoneLocation, setUsePhoneLocation] = useState(false);
  const [searchOn, setSearchOn] = useState(false);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [searchFailed, setSearchFailed] = useState(false);
  const [typedVillage, setTypedVillage] = useState("");
  const [pins, setPins] = useState<Pin[]>([]);
  const [pinId, setPinId] = useState("");
  const [savePin, setSavePin] = useState(false);

  useEffect(() => {
    maps.addressSearchOn().then(setSearchOn);
    maps.pins().then(setPins).catch(() => setPins([]));
  }, []);

  // Look up only what the farmer types, after a pause, to keep the number of paid calls low.
  useEffect(() => {
    if (!searchOn || typedVillage.trim().length < 3) {
      setSuggestions([]);
      return;
    }
    let stale = false;
    const timer = setTimeout(async () => {
      const res = await maps.autocomplete(typedVillage.trim()).catch(() => null);
      if (stale) return;
      setSearchFailed(!res?.available);
      setSuggestions(res?.available ? res.suggestions : []);
    }, 600);
    return () => { stale = true; clearTimeout(timer); };
  }, [typedVillage, searchOn]);

  function pickSuggestion(s: Suggestion) {
    setForm((f) => ({ ...f, pickup_village: (s.main_text || s.text.split(",")[0]).trim() }));
    setTypedVillage("");
    setSuggestions([]);
  }

  async function removePin() {
    try {
      await maps.deletePin(pinId);
      setPins((list) => list.filter((p) => p.id !== pinId));
      setPinId("");
    } catch {
      setError("Could not remove the saved point. Try again.");
    }
  }

  useEffect(() => {
    (async () => {
      try {
        const c = await lg.get<LgConfig>("/config");
        if (!c.booking_enabled) {
          navigate("/coming-soon/logistics", { replace: true });
          return;
        }
        setCfg(c);
        if (c.open_districts.length === 1) {
          setForm((f) => ({ ...f, pickup_state: c.open_districts[0].state, pickup_district: c.open_districts[0].district }));
        }
        const mine = await lg.get<{ bookings: Row[] }>("/bookings");
        setRows(mine.bookings);
        if (!mine.bookings.length) setTab("book");
      } catch (e: any) {
        setError(e?.message || "Could not load transport. Try again.");
      }
      lg.get("/driver/me").then(() => setIsDriver(true)).catch(() => setIsDriver(false));
    })();
  }, [navigate]);

  const set = (k: keyof typeof form) => (e: any) =>
    setForm((f) => ({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));

  async function submit() {
    setError("");
    setBusy(true);
    try {
      const body: Record<string, any> = {
        pickup_state: form.pickup_state, pickup_district: form.pickup_district, pickup_village: form.pickup_village,
        drop_name: form.drop_name, goods: form.goods, weight_kg: Number(form.weight_kg), vehicle_type: form.vehicle_type,
        perishable: form.perishable,
      };
      for (const k of ["pickup_taluk", "pickup_pincode", "pickup_landmark", "drop_address", "notes"] as const)
        if (form[k].trim()) body[k] = form[k].trim();
      if (form.distance_km) body.distance_km = Number(form.distance_km);
      if (form.pickup_window_start) body.pickup_window_start = new Date(form.pickup_window_start).toISOString();
      const saved = pins.find((p) => p.id === pinId);
      if (saved) {
        body.pickup_lat = saved.lat;
        body.pickup_lng = saved.lng;
      } else if (usePhoneLocation && navigator.geolocation) {
        const pos = await new Promise<GeolocationPosition | null>((resolve) =>
          navigator.geolocation.getCurrentPosition(resolve, () => resolve(null), { timeout: 8000, maximumAge: 120000 }));
        if (pos) {
          body.pickup_lat = pos.coords.latitude;
          body.pickup_lng = pos.coords.longitude;
          // Saving the point is optional: a failure here must not stop the booking.
          if (savePin) await maps.savePin(form.pickup_village, pos.coords.latitude, pos.coords.longitude).catch(() => undefined);
        }
      }
      const b = await lg.post<{ id: string }>("/bookings", body);
      navigate(`/transport/${b.id}`);
    } catch (e: any) {
      setError(e instanceof LogisticsError ? e.message : "Could not book. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const ready = form.pickup_district && form.pickup_village.length >= 2 && form.drop_name.length >= 2 &&
    form.goods.length >= 2 && Number(form.weight_kg) > 0 && form.vehicle_type;

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-4 p-4 lg:py-8">
      <div className="flex items-center justify-between gap-2">
        <PageHeader title="Transport" />
        {isDriver && (
          <button onClick={() => navigate("/driver")} className="pill !border-forest !text-forest">
            Driver mode
          </button>
        )}
      </div>
      {error && <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {cfg && (
        <>
          <div className="rounded-[18px] bg-forest p-4 text-cream">
            <p className="font-display text-[22px] font-bold leading-tight">Where is your load going?</p>
            <p className="mt-1.5 text-xs opacity-90">{cfg.fare_note}</p>
          </div>
          <div className="flex gap-1.5 rounded-full border border-line bg-white p-1">
            {(["book", "mine"] as const).map((t) => (
              <button key={t} onClick={() => setTab(t)}
                className={`min-h-10 flex-1 rounded-full text-sm font-semibold ${tab === t ? "bg-forest text-white" : "text-ink"}`}>
                {t === "book" ? "Book a vehicle" : "My bookings"}
              </button>
            ))}
          </div>

          {tab === "mine" && (
            <div className="flex flex-col gap-2">
              {!rows.length && <p className="text-sm text-ink-soft">You have no bookings yet.</p>}
              {rows.map((r) => (
                <button key={r.id} onClick={() => navigate(`/transport/${r.id}`)}
                  className="card text-left">
                  <div className="flex justify-between text-sm"><b>{r.ref}</b><span className="text-ink-soft">{new Date(r.created_at).toLocaleDateString()}</span></div>
                  <div className="mt-1 text-sm">{r.village} → {r.drop}</div>
                  <div className="mt-1 text-xs font-semibold text-forest">{STATUS_LABEL[r.status] || r.status}</div>
                </button>
              ))}
            </div>
          )}

          {tab === "book" && (
            <div className="card flex flex-col gap-3">
              <label className="text-sm font-semibold">Pickup district</label>
              <select className={field} value={`${form.pickup_state}|${form.pickup_district}`}
                onChange={(e) => { const [s, d] = e.target.value.split("|"); setForm((f) => ({ ...f, pickup_state: s, pickup_district: d })); }}>
                <option value="|">Choose</option>
                {cfg.open_districts.map((d) => <option key={d.state + d.district} value={`${d.state}|${d.district}`}>{d.district}, {d.state}</option>)}
              </select>
              <input className={field} placeholder="Village" value={form.pickup_village}
                onChange={(e) => { set("pickup_village")(e); setTypedVillage(e.target.value); }} />
              {suggestions.length > 0 && (
                <div className="-mt-1 overflow-hidden rounded-[14px] border border-line bg-white">
                  {suggestions.map((s) => (
                    <button key={s.place_id} type="button" onClick={() => pickSuggestion(s)}
                      className="block min-h-11 w-full border-b border-line px-3.5 py-2 text-left text-sm">
                      {s.text}
                    </button>
                  ))}
                  <p translate="no" className="px-3.5 py-1.5 text-right text-xs text-[#5E5E5E]">Google Maps</p>
                </div>
              )}
              {searchFailed && <p className="-mt-1 text-xs text-ink-soft">Suggestions are unavailable. Type the village name.</p>}
              <input className={field} placeholder="Taluk (optional)" value={form.pickup_taluk} onChange={set("pickup_taluk")} />
              <input className={field} placeholder="Landmark, e.g. near the temple" value={form.pickup_landmark} onChange={set("pickup_landmark")} />
              <input className={field} placeholder="PIN code (optional)" inputMode="numeric" maxLength={6} value={form.pickup_pincode} onChange={set("pickup_pincode")} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={usePhoneLocation} onChange={(e) => setUsePhoneLocation(e.target.checked)} />
                I am at the pickup point: use my phone's location to find nearby drivers
              </label>
              {usePhoneLocation && !pinId && (
                <label className="ml-6 flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={savePin} onChange={(e) => setSavePin(e.target.checked)} />
                  Save this pickup point for next time
                </label>
              )}
              {pins.length > 0 && (
                <div className="flex items-center gap-2">
                  <select aria-label="Saved pickup point" className={`${field} min-w-0 flex-1`} value={pinId} onChange={(e) => setPinId(e.target.value)}>
                    <option value="">Or use a saved pickup point</option>
                    {pins.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                  </select>
                  {pinId && <button type="button" onClick={removePin} className="pill">Remove</button>}
                </div>
              )}
              <label className="mt-2 text-sm font-semibold">Drop</label>
              <input className={field} placeholder="Market or buyer name" value={form.drop_name} onChange={set("drop_name")} />
              <input className={field} placeholder="Drop address (optional)" value={form.drop_address} onChange={set("drop_address")} />
              <label className="mt-2 text-sm font-semibold">Goods</label>
              <input className={field} placeholder="What are you sending? e.g. Tomato" value={form.goods} onChange={set("goods")} />
              <input className={field} placeholder="Weight in kg" inputMode="numeric" value={form.weight_kg} onChange={set("weight_kg")} />
              <p className="mt-2 text-sm font-semibold">Choose a vehicle</p>
              <div role="radiogroup" aria-label="Vehicle type" className="flex flex-col gap-2">
                {cfg.vehicle_types.map((v) => {
                  const on = form.vehicle_type === v.key;
                  return (
                    <button key={v.key} type="button" role="radio" aria-checked={on} onClick={() => setForm((f) => ({ ...f, vehicle_type: v.key }))}
                      className={`flex min-h-[60px] items-center gap-3 rounded-[14px] border px-3.5 text-left ${on ? "border-[1.5px] border-forest bg-leaf-pale/50" : "border-line bg-white"}`}>
                      <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-saffron-pale text-forest"><Icon name="truck" size={22} /></span>
                      <span className="flex-1 text-sm font-semibold">{v.label}</span>
                      {on && <Icon name="check" className="text-forest" />}
                    </button>
                  );
                })}
              </div>
              <input className={field} placeholder="Distance in km, if you know it (optional)" inputMode="decimal" value={form.distance_km} onChange={set("distance_km")} />
              <label className="text-sm text-ink-soft">Pickup time (optional)</label>
              <input className={field} type="datetime-local" value={form.pickup_window_start} onChange={set("pickup_window_start")} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={form.perishable} onChange={set("perishable")} /> Goods spoil quickly
              </label>
              <textarea className={field} placeholder="Notes for the driver (optional)" maxLength={500} value={form.notes} onChange={set("notes")} />

              <div className="rounded-xl bg-saffron-pale p-3 text-sm text-ink-soft">
                <p className="font-semibold text-forest">Before you book</p>
                <p className="mt-1">The pre-booking fee for your village is shown on the next screen, before you pay.</p>
                <p className="mt-1">{cfg.fee_payment}</p>
                <p className="mt-1">{cfg.fare_note}</p>
                <p className="mt-2 font-semibold text-forest">If a booking is cancelled</p>
                <ul className="mt-1 list-disc pl-5">
                  {Object.entries(cfg.cancellation_rules).map(([k, r]) => (
                    <li key={k}>{CANCEL_LABEL[k] || k}: booking fee {r.fee === "refund" ? "refunded" : "not refunded"}</li>
                  ))}
                </ul>
              </div>
              <button disabled={!ready || busy} onClick={submit}
                className="btn-primary">
                {busy ? "Booking…" : "Book"}
              </button>
            </div>
          )}
        </>
      )}
      {!cfg && !error && <div className="h-40 animate-pulse rounded-3xl bg-white" />}
    </div>
  );
}
