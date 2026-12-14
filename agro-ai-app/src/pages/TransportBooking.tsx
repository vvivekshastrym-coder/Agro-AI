import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { apiUrl } from "../lib/api";
import { LogisticsError, STATUS_LABEL, lg, rupees } from "../lib/logisticsApi";

type View = {
  id: string; ref: string; status: string;
  pickup: { village: string; district: string; landmark: string | null };
  drop: { name: string }; goods: string; weight_kg: number; vehicle_type: string;
  prebooking_fee_paise: number; fee_status: string;
  quote: { total_paise: number; distance_km: number; approximate: boolean } | null; fare_note: string;
  agreed_rate_paise: number | null; rate_locked: boolean;
  pending_rate_change: { new_rate_paise: number; old_rate_paise: number; reason: string } | null;
  pickup_pin: string | null; drop_pin: string | null; pin_note: string;
  driver: { name: string; phone: string | null; verified: boolean; vehicle_type: string | null; registration: string | null;
            rating: number | null; completed_trips: number } | null;
  fare_received_paise: number | null; fare_method: string | null; fare_confirmed: boolean;
  cancel_reason: string | null; share_link_token: string | null;
  timeline: { kind: string; at: string }[];
};

const FEE_LABEL: Record<string, string> = {
  pending: "Not paid yet", received_offline: "Paid to Agro AI staff", collect_by_driver: "Pay to the driver",
  collected_by_driver: "Paid to the driver", waived: "No fee for your village", refunded: "Will be refunded", kept: "Not refunded",
};

const card = "card";
const btn = "min-h-[50px] rounded-[14px] px-4 text-base font-semibold";

export default function TransportBooking() {
  const { id = "" } = useParams();
  const [v, setV] = useState<View | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [stars, setStars] = useState(0);
  const [dispute, setDispute] = useState({ open: false, category: "damaged", description: "" });

  const load = useCallback(async () => {
    try {
      setV(await lg.get<View>(`/bookings/${id}`));
      setError("");
    } catch (e: any) {
      setError(e?.message || "Could not load this booking.");
    }
  }, [id]);

  useEffect(() => {
    load();
    const t = window.setInterval(load, 20000); // keep status fresh without heavy polling
    return () => window.clearInterval(t);
  }, [load]);

  async function act(path: string, body: unknown = {}, done = "") {
    setBusy(true);
    setMsg("");
    try {
      const res = await lg.post<any>(`/bookings/${id}${path}`, body);
      if (res && res.id === id) setV(res);
      else await load();
      if (done) setMsg(done);
    } catch (e: any) {
      setMsg(e instanceof LogisticsError ? e.message : "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  }

  if (!v) {
    return (
      <div className="mx-auto max-w-[560px] p-4">
        {error ? <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p> : <div className="h-60 animate-pulse rounded-3xl bg-white" />}
      </div>
    );
  }

  const active = ["assigned", "arrived", "loaded", "in_transit"].includes(v.status);
  const canCancel = ["awaiting_fee", "searching", "no_driver", "assigned", "arrived"].includes(v.status);
  const shareUrl = v.share_link_token ? apiUrl(`/api/trip-share/${v.share_link_token}`) : "";

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-4 p-4 lg:py-8">
      <PageHeader title={`Booking ${v.ref}`} />

      <div className="rounded-[18px] bg-forest p-4 text-cream">
        <p className="text-xs opacity-85">Trip status</p>
        <p className="font-display text-xl font-bold">{STATUS_LABEL[v.status] || v.status}</p>
      </div>

      <div className={card}>
        <p className="text-sm font-semibold">{v.pickup.village}{v.pickup.landmark ? ` (${v.pickup.landmark})` : ""} → {v.drop.name}</p>
        <p className="text-sm text-ink-soft">{v.goods}, {v.weight_kg} kg</p>
        {v.cancel_reason && <p className="mt-2 text-sm text-red-700">Reason: {v.cancel_reason}</p>}
      </div>

      <div className={card}>
        <p className="section-title">Money</p>
        <div className="mt-2 flex justify-between text-sm"><span>Pre-booking fee</span><b>{rupees(v.prebooking_fee_paise)}</b></div>
        <p className="text-xs text-ink-soft">{FEE_LABEL[v.fee_status] || v.fee_status}</p>
        {v.status === "awaiting_fee" && (
          <p className="mt-2 rounded-xl bg-cream p-3 text-sm">Pay this fee to Agro AI staff and keep the receipt. Your booking is confirmed when staff mark it received.</p>
        )}
        {v.quote && (
          <div className="mt-3 flex justify-between text-sm"><span>Approximate fare ({v.quote.distance_km} km)</span><b>{rupees(v.quote.total_paise)}</b></div>
        )}
        <p className="mt-1 text-xs text-ink-soft">{v.fare_note}</p>
        {v.agreed_rate_paise !== null && (
          <div className="mt-3 flex justify-between text-sm"><span>Rate {v.rate_locked ? "locked" : "proposed by driver"}</span><b>{rupees(v.agreed_rate_paise)}</b></div>
        )}
        {v.status === "arrived" && v.agreed_rate_paise !== null && !v.rate_locked && (
          <button disabled={busy} onClick={() => act("/confirm-rate", {}, "Rate confirmed and locked.")} className={`${btn} mt-3 w-full bg-forest text-white`}>
            Confirm rate {rupees(v.agreed_rate_paise)}
          </button>
        )}
        {v.pending_rate_change && (
          <div className="mt-3 rounded-xl bg-saffron-pale p-3 text-sm">
            <p>Agro AI staff approved a rate change to <b>{rupees(v.pending_rate_change.new_rate_paise)}</b>: {v.pending_rate_change.reason}</p>
            <button disabled={busy} onClick={() => act("/confirm-rate-change", {}, "New rate confirmed.")} className={`${btn} mt-2 w-full bg-forest text-white`}>
              I agree to the new rate
            </button>
          </div>
        )}
        {v.fare_received_paise !== null && (
          <div className="mt-3 text-sm">
            <div className="flex justify-between"><span>Driver recorded fare received ({v.fare_method})</span><b>{rupees(v.fare_received_paise)}</b></div>
            {!v.fare_confirmed ? (
              <button disabled={busy} onClick={() => act("/confirm-fare", {}, "Thank you. Fare confirmed.")} className={`${btn} mt-2 w-full bg-forest text-white`}>
                Yes, I paid this amount
              </button>
            ) : <p className="text-xs text-forest">You confirmed this payment.</p>}
          </div>
        )}
      </div>

      {(v.pickup_pin || v.drop_pin) && (
        <div className={card}>
          <p className="section-title">Your PINs</p>
          {([["Pickup PIN", v.pickup_pin], ["Drop PIN", v.drop_pin]] as const).map(([label, pin]) => pin && (
            <div key={label} className="mt-3">
              <p className="mb-1.5 text-sm font-semibold">{label}</p>
              <div className="flex gap-1.5" aria-label={`${label} ${pin}`}>
                {pin.split("").map((d, i) => <span key={i} aria-hidden="true" className="flex h-12 w-10 items-center justify-center rounded-[10px] border border-forest font-display text-xl font-bold">{d}</span>)}
              </div>
            </div>
          ))}
          <p className="mt-2 text-xs text-ink-soft">{v.pin_note}</p>
        </div>
      )}

      {v.driver && (
        <div className={card}>
          <p className="section-title">Driver</p>
          <p className="mt-1 text-sm">{v.driver.name} {v.driver.verified && <span className="ml-1 rounded-full bg-cream px-2 text-xs text-forest">Verified</span>}</p>
          <p className="text-sm text-ink-soft">{v.driver.vehicle_type} {v.driver.registration}</p>
          {v.driver.rating !== null && <p className="text-xs text-ink-soft">Rating {v.driver.rating} from {v.driver.completed_trips} trips</p>}
          {v.driver.phone && <a href={`tel:${v.driver.phone}`} className={`${btn} mt-3 block w-full border border-line text-center text-forest`}>Call driver</a>}
        </div>
      )}

      {active && (
        <div className={card}>
          <p className="section-title">Safety</p>
          {shareUrl && (
            <button onClick={() => navigator.share ? navigator.share({ title: v.ref, url: shareUrl }).catch(() => {}) : navigator.clipboard?.writeText(shareUrl).then(() => setMsg("Trip link copied."))}
              className={`${btn} mt-2 w-full border border-line text-forest`}>Share trip link</button>
          )}
          <button disabled={busy} onClick={() => window.confirm("Send an SOS alert to Agro AI staff?") && act("/sos", {}, "Agro AI staff have been alerted. If anyone is in danger, call 112.")}
            className={`${btn} mt-2 w-full bg-red-600 text-white`}>SOS</button>
        </div>
      )}

      {canCancel && (
        <div className={card}>
          <p className="section-title">Cancel booking</p>
          <input className="field mt-2" placeholder="Reason" value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} />
          <button disabled={busy || cancelReason.trim().length < 3}
            onClick={() => act("/cancel", { reason: cancelReason.trim() }, "Booking cancelled.")}
            className={`${btn} mt-2 w-full border border-red-300 text-red-700 disabled:opacity-50`}>Cancel booking</button>
          {v.status === "arrived" || v.status === "assigned" ? (
            <button disabled={busy || cancelReason.trim().length < 3}
              onClick={() => act("/cancel", { reason: cancelReason.trim(), kind: "driver_no_show" }, "Reported. We will find another driver.")}
              className="mt-2 w-full text-sm text-ink-soft underline disabled:opacity-50">The driver did not come</button>
          ) : null}
        </div>
      )}

      {v.status === "completed" && (
        <div className={card}>
          <p className="section-title">Rate your driver</p>
          <div className="mt-2 flex gap-2">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} onClick={() => setStars(n)} className={`h-11 w-11 text-3xl ${stars >= n ? "text-saffron" : "text-line"}`}>★</button>
            ))}
          </div>
          <button disabled={!stars || busy} onClick={() => act("/rate", { stars }, "Thank you for rating.")} className={`${btn} mt-3 w-full bg-forest text-white disabled:opacity-50`}>Send rating</button>
        </div>
      )}

      {["assigned", "arrived", "in_transit", "delivered", "completed"].includes(v.status) && (
        <div className={card}>
          {!dispute.open ? (
            <button onClick={() => setDispute((d) => ({ ...d, open: true }))} className="text-sm text-ink-soft underline">Report a problem</button>
          ) : (
            <>
              <select className="field" value={dispute.category} onChange={(e) => setDispute((d) => ({ ...d, category: e.target.value }))}>
                <option value="damaged">Goods damaged</option>
                <option value="missing">Goods missing</option>
                <option value="overcharging">Charged more than agreed</option>
                <option value="no_show">Driver did not come</option>
                <option value="other">Other</option>
              </select>
              <textarea className="field mt-2 py-3" placeholder="What happened?" maxLength={2000}
                value={dispute.description} onChange={(e) => setDispute((d) => ({ ...d, description: e.target.value }))} />
              <button disabled={busy || dispute.description.trim().length < 10}
                onClick={() => act("/disputes", { category: dispute.category, description: dispute.description.trim() }, "Reported. Agro AI staff will contact you.").then(() => setDispute({ open: false, category: "damaged", description: "" }))}
                className={`${btn} mt-2 w-full bg-forest text-white disabled:opacity-50`}>Send report</button>
            </>
          )}
        </div>
      )}

      {msg && <p className="rounded-xl bg-cream p-3 text-sm">{msg}</p>}

      <div className={card}>
        <p className="section-title">History</p>
        <ul className="mt-3 flex flex-col gap-2.5">
          {v.timeline.map((t, i) => (
            <li key={i} className="flex items-start gap-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-forest text-white"><Icon name="check" size={14} /></span>
              <span>
                <span className="block text-sm font-semibold capitalize">{t.kind.replace(/_/g, " ")}</span>
                <span className="text-xs text-ink-soft">{new Date(t.at).toLocaleString()}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
