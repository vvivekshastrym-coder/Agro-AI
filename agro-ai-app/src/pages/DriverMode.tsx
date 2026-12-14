import { AgroLogo } from "../components/AgroLogo";
import { Icon } from "../components/Icon";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  LogisticsError, STATUS_LABEL, compressPhoto, enqueue, flushQueue, lg, queuePhoto, readQueue, rupees, uploadPhoto,
} from "../lib/logisticsApi";
import { directionsUrl } from "../lib/directions";

type Trip = {
  id: string; ref: string; status: string;
  pickup: { village: string; taluk: string | null; district: string; pincode: string | null; landmark: string | null; lat: number | null; lng: number | null };
  drop: { name: string; address: string | null; district: string | null }; goods: string; weight_kg: number; perishable: boolean;
  farmer_name: string | null; farmer_phone: string | null; quote_total_paise: number | null;
  agreed_rate_paise: number | null; rate_locked: boolean; fee_to_collect_paise: number;
  next_step: string | null;
};
type Me = {
  driver_profile_id: string; name: string; can_work: boolean; blocked_reason: string | null; online: boolean;
  balance_owed_paise: number; completed_trips: number; rating: number | null; blocked: boolean; appeal_pending: boolean;
  active_trip: Trip | null;
};
type Offer = {
  offer_id: string; expires_at: string; distance_km: number | null; distance_note: string;
  booking: { ref: string; pickup_village: string; pickup_district: string; landmark: string | null; drop: string; goods: string;
             weight_kg: number; perishable: boolean; quote_total_paise: number | null };
};

const card = "card";
const btn = "w-full rounded-[14px] py-3.5 text-base font-semibold";
const input = "field text-center !text-2xl tracking-widest";

// While offline, show the step that would come next so the driver can keep working; the server re-checks on sync.
const NEXT_OFFLINE: Record<string, string> = {
  arrive: "pickup_pin", pickup_pin: "propose_rate", propose_rate: "wait_rate_confirmation", load_photo: "start",
  start: "drop_pin", drop_pin: "delivery_photo", delivery_photo: "deliver", deliver: "fare_received", fare_received: "",
};

const STEP_TITLE: Record<string, string> = {
  arrive: "Go to the pickup point", pickup_pin: "Ask the farmer for the pickup PIN", propose_rate: "Agree the rate with the farmer",
  wait_rate_confirmation: "Waiting for the farmer or staff to confirm the rate", load_photo: "Take a photo of the loaded goods",
  start: "Start the trip", drop_pin: "Ask for the drop PIN at the destination", delivery_photo: "Take a delivery photo",
  deliver: "Mark as delivered", fare_received: "Record the fare you received",
};

/** Driver screens for approved drivers (same account as the website registration). */
export default function DriverMode() {
  const navigate = useNavigate();
  const [me, setMe] = useState<Me | null>(null);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [pin, setPin] = useState("");
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<"cash" | "upi">("cash");
  const [queued, setQueued] = useState(readQueue().length);
  const [appeal, setAppeal] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const photoKind = useRef("load");

  const load = useCallback(async () => {
    try {
      const m = await lg.get<Me>("/driver/me");
      setMe(m);
      if (m.online && !m.active_trip) setOffers((await lg.get<{ offers: Offer[] }>("/driver/offers")).offers);
      else setOffers([]);
      setError("");
    } catch (e: any) {
      if (e?.status === 403) setError("Driver mode is for approved drivers. Register as a driver on the Agro AI website with this account.");
      else if (e?.code !== "OFFLINE") setError(e?.message || "Could not load.");
    }
  }, []);

  const sync = useCallback(async () => {
    if (!readQueue().length) return;
    const r = await flushQueue().catch(() => null);
    setQueued(readQueue().length);
    if (r && r.rejected.length) setMsg(`Some saved steps were not accepted (${r.rejected.map((x) => x.code).join(", ")}). Agro AI staff will check.`);
    else if (r && r.sent) setMsg("Saved steps were sent.");
    await load();
  }, [load]);

  useEffect(() => {
    load();
    sync();
    const t = window.setInterval(() => { sync(); load(); }, 15000);
    window.addEventListener("online", sync);
    return () => { window.clearInterval(t); window.removeEventListener("online", sync); };
  }, [load, sync]);

  // Location only while online for work; lower frequency to save battery and data.
  useEffect(() => {
    if (!me?.online || !navigator.geolocation) return;
    const send = () => navigator.geolocation.getCurrentPosition(
      (p) => lg.post("/driver/location", { lat: p.coords.latitude, lng: p.coords.longitude }).catch(() => {}),
      () => {}, { maximumAge: 60000, timeout: 10000 });
    send();
    const t = window.setInterval(send, me.active_trip ? 60000 : 180000);
    return () => window.clearInterval(t);
  }, [me?.online, me?.active_trip]);

  async function run(fn: () => Promise<any>, done = "") {
    setBusy(true);
    setMsg("");
    try {
      await fn();
      if (done) setMsg(done);
      setPin("");
      await load();
    } catch (e: any) {
      setMsg(e instanceof LogisticsError ? e.message : "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleOnline(on: boolean) {
    await run(async () => {
      let pos: GeolocationPosition | null = null;
      if (on && navigator.geolocation) {
        pos = await new Promise((resolve) => navigator.geolocation.getCurrentPosition(resolve, () => resolve(null), { timeout: 8000 }));
      }
      await lg.post("/driver/availability", { online: on, ...(pos ? { lat: pos.coords.latitude, lng: pos.coords.longitude } : {}) });
    }, on ? "You are online. New trip requests appear here." : "You are offline.");
  }

  function advanceOffline(trip: Trip, done: string) {
    if (trip.next_step !== done) return;
    setMe((m) => (m && m.active_trip ? { ...m, active_trip: { ...m.active_trip, next_step: NEXT_OFFLINE[done] || null } } : m));
  }

  /** A trip step: sent now, or saved on the phone when there is no signal and sent later. */
  async function step(trip: Trip, type: "arrive" | "pickup_pin" | "propose_rate" | "start" | "drop_pin" | "deliver" | "fare_received",
                      path: string, body: Record<string, any> = {}) {
    setBusy(true);
    setMsg("");
    try {
      await lg.post(`/driver/trips/${trip.id}/${path}`, body);
      setPin("");
      await load();
    } catch (e: any) {
      if (e?.code === "OFFLINE") {
        enqueue({ booking_id: trip.id, type, ...body });
        setQueued(readQueue().length);
        advanceOffline(trip, type);
        setPin("");
        setMsg("No signal. This step is saved on your phone and will be sent when you are back online.");
      } else setMsg(e instanceof LogisticsError ? e.message : "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function onPhoto(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    const trip = me?.active_trip;
    if (!file || !trip) return;
    setBusy(true);
    setMsg("Preparing photo…");
    const blob = await compressPhoto(file);
    try {
      await uploadPhoto(trip.id, photoKind.current, blob);
      setMsg("Photo saved.");
      await load();
    } catch (err: any) {
      if (err?.code === "OFFLINE") {
        await queuePhoto(trip.id, photoKind.current, blob);
        setQueued(readQueue().length);
        if (photoKind.current === "load" || photoKind.current === "delivery") advanceOffline(trip, `${photoKind.current}_photo`);
        setMsg("No signal. The photo is saved on your phone and will upload later.");
      } else setMsg(err?.message || "Could not upload the photo.");
    } finally {
      setBusy(false);
    }
  }

  const takePhoto = (kind: string) => { photoKind.current = kind; fileRef.current?.click(); };
  const trip = me?.active_trip || null;
  const next = trip?.next_step || null;

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-4 p-4 lg:py-8">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-2">
          <AgroLogo className="h-10 w-10 rounded-full bg-white object-cover" />
          <span className="font-display text-[19px] font-bold text-forest">Agro AI</span>
          <span className="rounded-lg bg-saffron-pale px-2 py-0.5 text-[11px] font-bold">Driver</span>
        </span>
        <button onClick={() => navigate("/transport")} aria-label="Back to Transport" className="flex h-11 w-11 items-center justify-center rounded-full border border-line bg-white">
          <Icon name="chevron" className="rotate-180" />
        </button>
      </div>
      <input ref={fileRef} type="file" accept="image/*" capture="environment" className="hidden" onChange={onPhoto} />
      {error && <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {queued > 0 && <p className="rounded-xl bg-saffron-pale p-3 text-sm">{queued} step(s) waiting for signal. <button onClick={sync} className="underline">Send now</button></p>}
      {msg && <p className="rounded-xl bg-cream p-3 text-sm">{msg}</p>}

      {me && (
        <div className="rounded-[18px] bg-forest p-4 text-cream">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="font-display text-xl font-bold">{me.online ? "You're online" : "You're offline"}</p>
              <p className="text-xs opacity-90">{me.name || "Driver"} · {me.completed_trips} trips{me.rating !== null ? ` · rating ${me.rating}` : ""}</p>
            </div>
            {!trip && (
              <button role="switch" aria-checked={me.online} aria-label={me.online ? "Go offline" : "Go online"} disabled={busy || (!me.can_work && !me.online)} onClick={() => toggleOnline(!me.online)}
                className={`relative h-8 w-14 shrink-0 rounded-full disabled:opacity-50 ${me.online ? "bg-saffron" : "bg-white/30"}`}>
                <span className={`absolute top-1 h-6 w-6 rounded-full bg-white transition-all ${me.online ? "left-7" : "left-1"}`} />
              </button>
            )}
          </div>
        </div>
      )}
      {me && (
        <div className="grid grid-cols-2 gap-2.5">
          <div className="card !p-3"><p className="text-xs text-ink-soft">Trips completed</p><p className="font-display text-2xl font-bold">{me.completed_trips}</p></div>
          <div className="card !p-3"><p className="text-xs text-ink-soft">Requests nearby</p><p className="font-display text-2xl font-bold">{offers.length}</p></div>
        </div>
      )}
      {me && (me.balance_owed_paise > 0 || me.blocked_reason || (me.blocked && !me.appeal_pending)) && (
        <div className={card}>
          {me.balance_owed_paise > 0 && <p className="mt-2 text-sm">You owe Agro AI {rupees(me.balance_owed_paise)} (booking fees you collected). Settle with staff.</p>}
          {me.blocked_reason && <p className="mt-2 text-sm text-red-700">{me.blocked_reason}</p>}
          {me.blocked && !me.appeal_pending && (
            <div className="mt-3">
              <textarea className="field py-3" placeholder="Explain why the block should be lifted" maxLength={1000}
                value={appeal} onChange={(e) => setAppeal(e.target.value)} />
              <button disabled={busy || appeal.trim().length < 10} onClick={() => run(() => lg.post("/driver/appeal", { text: appeal.trim() }), "Appeal sent.")}
                className={`${btn} mt-2 border border-line text-forest disabled:opacity-50`}>Send appeal</button>
            </div>
          )}
        </div>
      )}

      {!trip && me?.online && (
        <div className="flex flex-col gap-3">
          <h2 className="section-title">New requests near you</h2>
          {!offers.length && <p className="text-sm text-ink-soft">No trip requests right now. Keep the app open.</p>}
          {offers.map((o) => (
            <div key={o.offer_id} className={card}>
              <p className="text-sm font-semibold">{o.booking.pickup_village}{o.booking.landmark ? ` (${o.booking.landmark})` : ""} → {o.booking.drop}</p>
              <p className="text-sm text-ink-soft">{o.booking.goods}, {o.booking.weight_kg} kg{o.booking.perishable ? " · spoils quickly" : ""}</p>
              {o.distance_km !== null && <p className="text-xs text-ink-soft">About {o.distance_km} km away ({o.distance_note.toLowerCase()})</p>}
              {o.booking.quote_total_paise !== null && <><p className="mt-2 flex items-end justify-between"><span className="text-xs text-ink-soft">Approximate fare</span><span className="font-display text-xl font-bold">{rupees(o.booking.quote_total_paise)}</span></p><p className="text-xs text-ink-soft">Agree the final rate at pickup</p></>}
              <p className="text-xs text-ink-soft">Answer before {new Date(o.expires_at).toLocaleTimeString()}</p>
              <div className="mt-3 grid grid-cols-2 gap-2">
                <button disabled={busy} onClick={() => run(() => lg.post(`/driver/offers/${o.offer_id}/decline`), "Declined.")} className={`${btn} border border-line text-ink-soft`}>Decline</button>
                <button disabled={busy} onClick={() => run(() => lg.post(`/driver/offers/${o.offer_id}/accept`), "Trip accepted. Go to the pickup point.")} className={`${btn} bg-saffron text-ink`}>Accept job</button>
              </div>
            </div>
          ))}
        </div>
      )}

      {trip && (
        <div className={card}>
          <div className="flex justify-between text-sm"><b>{trip.ref}</b><span className="rounded-full bg-leaf-pale px-2.5 py-0.5 text-xs font-bold text-forest">{STATUS_LABEL[trip.status] || trip.status}</span></div>
          <p className="mt-2 text-sm">{trip.pickup.village}{trip.pickup.landmark ? ` (${trip.pickup.landmark})` : ""} → {trip.drop.name}</p>
          <p className="text-sm text-ink-soft">{trip.goods}, {trip.weight_kg} kg</p>
          {trip.farmer_phone && <a href={`tel:${trip.farmer_phone}`} className={`${btn} mt-3 block border border-line text-center text-forest`}>Call {trip.farmer_name || "farmer"}</a>}
          {trip.fee_to_collect_paise > 0 && <p className="mt-2 text-sm">Collect the booking fee {rupees(trip.fee_to_collect_paise)} for Agro AI.</p>}
          {trip.agreed_rate_paise !== null && <p className="mt-2 text-sm">Rate {rupees(trip.agreed_rate_paise)} {trip.rate_locked ? "(locked)" : "(waiting for confirmation)"}</p>}

          {trip.status === "assigned" && (
            <>
              <a href={directionsUrl(trip.pickup, [trip.pickup.village, trip.pickup.taluk, trip.pickup.district, trip.pickup.pincode])}
                className={`${btn} mt-3 block border border-line text-center text-forest`}>Directions to pickup</a>
              {trip.pickup.lat === null && <p className="mt-1 text-xs text-ink-soft">No farm pin: Google Maps searches the village name. Call the farmer to confirm the spot.</p>}
            </>
          )}
          {(trip.status === "in_transit" || next === "start" || next === "drop_pin") && (
            <a href={directionsUrl(null, [trip.drop.name, trip.drop.address, trip.drop.district])}
              className={`${btn} mt-3 block border border-line text-center text-forest`}>Directions to drop</a>
          )}

          {next && <p className="mt-4 text-base font-semibold text-forest">{STEP_TITLE[next] || next}</p>}
          <div className="mt-2 flex flex-col gap-2">
            {next === "arrive" && <button disabled={busy} onClick={() => step(trip, "arrive", "arrive")} className={`${btn} bg-forest text-white`}>I have arrived</button>}
            {(next === "pickup_pin" || next === "drop_pin") && (
              <>
                <input className={input} inputMode="numeric" maxLength={6} placeholder="------" value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} />
                <button disabled={busy || pin.length !== 6}
                  onClick={() => step(trip, next as "pickup_pin" | "drop_pin", next === "pickup_pin" ? "pickup-pin" : "drop-pin", { pin })}
                  className={`${btn} bg-forest text-white disabled:opacity-50`}>Check PIN</button>
              </>
            )}
            {next === "propose_rate" && (
              <>
                <input className={input} inputMode="numeric" placeholder="₹" value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^\d]/g, ""))} />
                <button disabled={busy || !amount} onClick={() => step(trip, "propose_rate", "propose-rate", { amount_paise: Number(amount) * 100 })}
                  className={`${btn} bg-forest text-white disabled:opacity-50`}>Send rate to farmer</button>
              </>
            )}
            {next === "wait_rate_confirmation" && <button onClick={load} className={`${btn} border border-line text-forest`}>Refresh</button>}
            {next === "load_photo" && <button disabled={busy} onClick={() => takePhoto("load")} className={`${btn} bg-forest text-white`}>Take load photo</button>}
            {next === "start" && <button disabled={busy} onClick={() => step(trip, "start", "start")} className={`${btn} bg-forest text-white`}>Start trip</button>}
            {next === "delivery_photo" && <button disabled={busy} onClick={() => takePhoto("delivery")} className={`${btn} bg-forest text-white`}>Take delivery photo</button>}
            {next === "deliver" && <button disabled={busy} onClick={() => step(trip, "deliver", "deliver")} className={`${btn} bg-forest text-white`}>Delivered</button>}
            {next === "fare_received" && (
              <>
                <input className={input} inputMode="numeric" placeholder="₹" value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^\d]/g, ""))} />
                <div className="grid grid-cols-2 gap-2">
                  {(["cash", "upi"] as const).map((m) => (
                    <button key={m} onClick={() => setMethod(m)} className={`rounded-xl py-3 text-sm font-semibold ${method === m ? "bg-forest text-white" : "border border-line"}`}>{m.toUpperCase()}</button>
                  ))}
                </div>
                <button disabled={busy || !amount} onClick={() => step(trip, "fare_received", "fare-received", { amount_paise: Number(amount) * 100, method })}
                  className={`${btn} bg-forest text-white disabled:opacity-50`}>Fare received</button>
              </>
            )}
            {["arrived", "in_transit"].includes(trip.status) && (
              <button disabled={busy} onClick={() => takePhoto("weighbridge")} className="text-sm text-ink-soft underline">Add another photo (weighbridge slip, gate)</button>
            )}
            <button disabled={busy} onClick={() => window.confirm("Send an SOS alert to Agro AI staff?") && run(() => lg.post(`/driver/trips/${trip.id}/sos`), "Agro AI staff have been alerted. If anyone is in danger, call 112.")}
              className={`${btn} mt-2 bg-red-600 text-white`}>SOS</button>
          </div>
        </div>
      )}
    </div>
  );
}
