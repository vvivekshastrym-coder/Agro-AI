import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { apiUrl } from "../lib/api";
import { LogisticsError, lg, rupees } from "../lib/logisticsApi";
import { LgKey, useLg } from "../lib/logisticsText";

type View = {
  id: string; ref: string; status: string; stage: string; updated_at: string;
  pickup: { village: string; landmark: string | null };
  drop: { name: string }; goods: string; weight_kg: number;
  prebooking_fee_paise: number; fee_status: string;
  quote: { total_paise: number } | null;
  agreed_rate_paise: number | null; rate_locked: boolean;
  pending_rate_change: { new_rate_paise: number; reason: string } | null;
  pickup_pin: string | null; drop_pin: string | null;
  driver: { name: string; phone: string | null; verified: boolean; vehicle_type: string | null; vehicle_label?: string | null; registration: string | null;
            rating: number | null; rating_count: number } | null;
  fare_received_paise: number | null; fare_method: string | null; fare_confirmed: boolean;
  cancel_reason: string | null; share_link_token: string | null; rated: boolean;
  cancellation_rules: Record<string, { fee: "refund" | "keep" | "partial" }>;
  discount_paise?: number;
  timeline: { kind: string; at: string }[];
};

/** How far the trip has got, on the four steps the farmer sees. */
const REACHED: Record<string, number> = {
  driver_arrived: 1, pickup_verified: 1, rate_locked: 1, loaded: 1, in_transit: 3, arrived_drop: 3,
  delivered: 4, fare_received: 4, completed: 4,
};
const PICKUP_DONE = ["pickup_verified", "rate_locked", "loaded", "in_transit", "arrived_drop", "delivered", "fare_received", "completed"];
const DROP_DONE = ["delivered", "fare_received", "completed"];
const DISPUTES = ["driver_behaviour", "miscommunication", "overcharging", "marked_paid_unpaid", "no_show", "damaged", "missing", "fee_problem", "wrong_discount", "other"];
const btn = "flex min-h-[50px] w-full items-center justify-center gap-2 rounded-[14px] px-4 text-base font-semibold disabled:opacity-50";

export default function TransportBooking() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { t, tx, when } = useLg();
  const [v, setV] = useState<View | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [codes, setCodes] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  const [dispute, setDispute] = useState({ open: false, category: "damaged", description: "" });

  const load = useCallback(async () => {
    try {
      const data = await lg.get<View>(`/bookings/${id}`);
      if (!data || !data.pickup || !data.drop) throw new Error(t("loadFail"));
      setV(data);
      setError("");
    } catch (e: any) {
      setError(e?.message || t("loadFail"));
    }
  }, [id]);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, 20000); // keep status fresh without heavy polling
    return () => window.clearInterval(timer);
  }, [load]);

  async function act(path: string, body: unknown = {}, done = "") {
    setBusy(true);
    setMsg("");
    try {
      await lg.post(`/bookings/${id}${path}`, body);
      await load();
      if (done) setMsg(done);
      return true;
    } catch (e: any) {
      setMsg(e instanceof LogisticsError ? e.message : t("saveFail"));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function share(text: string) {
    if (navigator.share) await navigator.share({ text }).catch(() => undefined);
    else await navigator.clipboard?.writeText(text).then(() => setMsg(t("copied"))).catch(() => undefined);
  }

  if (!v) {
    return (
      <div className="mx-auto max-w-[560px] p-4">
        {error ? <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p> : <div className="h-60 animate-pulse rounded-3xl bg-white" />}
      </div>
    );
  }

  const stage = v.stage;
  const reached = REACHED[stage] || 0;
  const done = ["fare_received", "completed"].includes(stage) || (stage === "disputed" && v.status === "completed");
  const active = ["assigned", "arrived", "in_transit"].includes(v.status);
  const canCancel = ["staff_review", "awaiting_fee", "searching", "no_driver", "assigned", "arrived"].includes(v.status);
  const route = `${v.pickup.village} → ${v.drop.name}`;
  const fare = v.fare_received_paise ?? v.agreed_rate_paise;
  const deliveredAt = v.timeline.find((e) => e.kind === "delivered")?.at;
  const receipt = [t("receiptTitle"), `${t("bookingId")}: ${v.ref}`, route, `${t("bookingFee")}: ${rupees(v.prebooking_fee_paise)}`,
    `${t("finalFare")}: ${rupees(fare)}`, `${t("paidBy")}: ${(v.fare_method || "").toUpperCase()}`,
    deliveredAt ? `${t("deliveredAt")}: ${when(deliveredAt)}` : "", v.driver ? `${t("driver")}: ${v.driver.name}` : ""].filter(Boolean).join("\n");

  const code = (name: LgKey, pin: string | null, used: boolean) => (
    <div className="card">
      <div className="flex justify-between text-sm font-semibold"><span>{t(name)}</span>{used && <span className="rounded-full bg-leaf-pale px-2 text-xs text-forest">{t("used")}</span>}</div>
      {pin && (
        <div className="mt-2 flex gap-1.5" aria-label={`${t(name)} ${pin}`}>
          {pin.split("").map((d, i) => <span key={i} aria-hidden="true" className="flex h-12 flex-1 items-center justify-center rounded-[10px] border border-forest font-display text-xl font-bold">{d}</span>)}
        </div>
      )}
    </div>
  );

  if (codes) {
    return (
      <div className="mx-auto flex max-w-[560px] flex-col gap-3 p-4 lg:py-8">
        <div className="flex items-center gap-3">
          <button onClick={() => setCodes(false)} aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-line bg-white"><Icon name="chevron" className="rotate-180" /></button>
          <h1 className="font-display text-lg font-bold">{t("tripCodes")}</h1>
        </div>
        <p className="text-sm text-ink-soft">{t("codesIntro")}</p>
        {code("pickupCode", v.pickup_pin, PICKUP_DONE.includes(stage))}
        {code("deliveryCode", v.drop_pin, DROP_DONE.includes(stage) || stage === "arrived_drop")}
        {v.drop_pin && <button className="btn-primary" onClick={() => share(t("shareText", { ref: v.ref, code: v.drop_pin! }))}>{t("shareCode")}</button>}
        <p className="text-xs text-ink-soft">{t("codeOnce")}</p>
        {msg && <p role="status" className="rounded-xl bg-cream p-3 text-sm">{msg}</p>}
      </div>
    );
  }

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-3 p-4 lg:py-8">
      <PageHeader title={v.ref} />

      <div className="rounded-[18px] bg-forest p-4 text-cream">
        <p className="font-display text-xl font-bold">
          {stage === "driver_assigned" && v.driver ? t("accepted", { name: v.driver.name }) : tx(`s_${stage}`)}
        </p>
        <p className="mt-0.5 text-sm">{stage === "driver_assigned" ? tx("s_driver_assigned") : route}</p>
        <p className="mt-1 text-xs opacity-85">{t("lastUpdate")}: {when(v.updated_at)}</p>
      </div>
      {v.cancel_reason && <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{t("reason")}: {v.cancel_reason}</p>}
      {msg && <p role="status" className="rounded-xl bg-saffron-pale p-3 text-sm">{msg}</p>}

      {/* Things the farmer has to act on come first. */}
      {v.status === "staff_review" && <p className="rounded-xl bg-saffron-pale p-3 text-sm">{t("staffReviewPlaced")}</p>}
      {v.status === "awaiting_fee" && <p className="rounded-xl bg-saffron-pale p-3 text-sm">{t("payNowHow")}</p>}
      {v.status === "arrived" && v.agreed_rate_paise !== null && !v.rate_locked && (
        <div className="card">
          <div className="flex justify-between text-sm"><span>{t("proposedRate")}</span><b>{rupees(v.agreed_rate_paise)}</b></div>
          <button disabled={busy} onClick={() => act("/confirm-rate")} className={`${btn} mt-3 bg-forest text-white`}>{t("confirmRate", { amount: rupees(v.agreed_rate_paise) })}</button>
        </div>
      )}
      {v.pending_rate_change && (
        <div className="card">
          <p className="text-sm">{t("rateChange", { amount: rupees(v.pending_rate_change.new_rate_paise), reason: v.pending_rate_change.reason })}</p>
          <button disabled={busy} onClick={() => act("/confirm-rate-change")} className={`${btn} mt-2 bg-forest text-white`}>{t("agreeRate")}</button>
        </div>
      )}
      {!!v.discount_paise && <p className="card text-sm font-semibold text-forest">{t("firstOffer", { amount: rupees(v.discount_paise) })}{v.agreed_rate_paise ? `. ${t("farePays", { amount: rupees(v.agreed_rate_paise - v.discount_paise) })}` : ""}</p>}
      {v.fare_received_paise !== null && !v.fare_confirmed && (
        <div className="card">
          <p className="text-sm">{t("driverRecorded", { amount: rupees(v.fare_received_paise), method: (v.fare_method || "").toUpperCase() })}</p>
          <button disabled={busy} onClick={() => act("/confirm-fare", {}, t("thanks"))} className={`${btn} mt-2 bg-forest text-white`}>{t("yesPaid")}</button>
          {stage !== "disputed" && (
            <button disabled={busy} onClick={() => act("/disputes", { category: "marked_paid_unpaid", description: t("noNotPaidText") }, t("reported"))}
              className={`${btn} mt-2 border border-red-300 text-red-700`}>{t("noNotPaid")}</button>
          )}
          <p className="mt-2 text-xs text-ink-soft">{t("notPaid")}</p>
        </div>
      )}

      {done && (
        <dl className="card flex flex-col gap-2 text-sm">
          {([["booking", v.ref], ["route", route], ...(deliveredAt ? [["deliveredAt", when(deliveredAt)]] : []),
            ["driver", v.driver?.name || "-"], ["finalFare", rupees(fare)], ["paidBy", (v.fare_method || "-").toUpperCase()]] as [LgKey, string][]).map(([k, value]) => (
            <div key={k} className="flex justify-between gap-3"><dt className="text-ink-soft">{t(k)}</dt><dd className="text-right font-semibold">{value}</dd></div>
          ))}
        </dl>
      )}
      {stage === "completed" && !v.rated && (
        <div className="card">
          <p className="section-title">{t("rateDriver")}</p>
          <div className="mt-2 flex justify-between">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} aria-label={`${n}`} aria-pressed={stars === n} onClick={() => setStars(n)} className={`h-12 w-12 text-3xl ${stars >= n ? "text-saffron" : "text-line"}`}>★</button>
            ))}
          </div>
          <textarea className="field mt-2 py-3" placeholder={t("comment")} maxLength={500} value={comment} onChange={(e) => setComment(e.target.value)} />
          <button disabled={!stars || busy} onClick={() => act("/rate", { stars, comment: comment.trim() || null }, t("thanks"))} className={`${btn} mt-2 bg-forest text-white`}>{t("sendRating")}</button>
        </div>
      )}
      {done && <button className="btn-primary" onClick={() => share(receipt)}>{t("receipt")}</button>}

      {v.driver && !done && (
        <div className="card">
          <div className="flex items-center gap-3">
            <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-leaf-pale font-display text-xl font-bold text-forest">{v.driver.name.slice(0, 1)}</span>
            <span>
              <span className="block text-base font-semibold">{v.driver.name}</span>
              {v.driver.verified && <span className="inline-flex items-center gap-1 text-xs font-semibold text-forest"><Icon name="shield" size={14} />{t("verified")}</span>}
            </span>
          </div>
          <div className="mt-3 flex justify-between gap-3 text-sm"><span className="text-ink-soft">{t("vehicle")}</span><b>{v.driver.vehicle_label || v.driver.vehicle_type?.replace(/_/g, " ")} · {v.driver.registration}</b></div>
          <p className="mt-1 text-sm text-ink-soft">
            {v.driver.rating !== null ? t("rating", { r: v.driver.rating, n: v.driver.rating_count }) : t("newDriver")}
          </p>
          {v.driver.phone && (
            <>
              <a href={`tel:${v.driver.phone}`} className={`${btn} mt-3 bg-forest text-white`}>{t("callDriver")}</a>
              <p className="mt-1 text-center text-xs text-ink-soft">{t("callNote")}</p>
            </>
          )}
        </div>
      )}

      {reached > 0 || active ? !done && (
        <>
          <div className="rounded-2xl border border-dashed border-line bg-leaf-pale/40 p-5 text-center text-sm text-ink-soft">
            <Icon name="pin" className="mx-auto mb-1" />{t("noLive")}
          </div>
          <ol className="card flex flex-col gap-3">
            {(["tl_arrived", "tl_loaded", "tl_way", "tl_delivered"] as LgKey[]).map((k, i) => {
              const complete = reached > i && !(i === 2 && reached < 4);
              return (
                <li key={k} className="flex gap-3">
                  <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${complete ? "bg-forest text-white" : "border border-line bg-white"}`}>{complete && <Icon name="check" size={14} />}</span>
                  <span>
                    <span className="block text-sm font-semibold">{t(k)}</span>
                    {i === 1 && (
                      <span className="block text-xs text-ink-soft">
                        {([["sub_code", PICKUP_DONE.includes(stage)], ["sub_rate", v.rate_locked],
                          ["sub_photo", ["loaded", "in_transit", "arrived_drop", ...DROP_DONE].includes(stage)]] as [LgKey, boolean][])
                          .map(([sub, ok]) => `${ok ? "✓" : "○"} ${t(sub)}`).join("  ")}
                      </span>
                    )}
                    {i === 3 && !complete && <span className="text-xs text-ink-soft">{t("sub_delivery")}</span>}
                  </span>
                </li>
              );
            })}
          </ol>
        </>
      ) : null}

      {(v.pickup_pin || v.drop_pin) && <button className="btn-primary" onClick={() => setCodes(true)}><Icon name="lock" />{t("tripCodes")}</button>}
      {v.status === "assigned" && <p className="text-xs text-ink-soft">{t("noDriverNote")}</p>}
      {["searching", "no_driver"].includes(v.status) && <p className="text-sm text-ink-soft">{t("noDriverNote")}</p>}

      {!done && (
        <div className="card">
          <p className="section-title">{t("money")}</p>
          <div className="mt-2 flex justify-between text-sm"><span>{t("bookingFee")}</span><b>{rupees(v.prebooking_fee_paise)}</b></div>
          <p className="text-xs text-ink-soft">{tx(`fee_${v.fee_status}`)}</p>
          {v.agreed_rate_paise !== null && v.rate_locked ? (
            <div className="mt-3 flex justify-between text-sm"><span>{t("agreedRate")}</span><b>{rupees(v.agreed_rate_paise)}</b></div>
          ) : v.quote && (
            <>
              <div className="mt-3 flex justify-between text-sm"><span>{t("approxFare")}</span><b>{rupees(v.quote.total_paise)}</b></div>
              <p className="text-xs text-ink-soft">{t("rateNote")}</p>
            </>
          )}
          <p className="mt-2 text-sm text-ink-soft">{v.goods} · {v.weight_kg} {t("kg")}</p>
        </div>
      )}

      {active && (
        <div className="grid grid-cols-2 gap-2">
          {v.share_link_token
            ? <button className="btn-outline" onClick={() => share(apiUrl(`/api/trip-share/${v.share_link_token}`))}>{t("shareTrip")}</button>
            : <span />}
          <button disabled={busy} onClick={() => window.confirm(t("sosAsk")) && act("/sos", {}, t("sosSent"))} className={`${btn} bg-red-600 text-white`}>SOS</button>
          <a href="tel:112" className={`${btn} flex items-center justify-center border-2 border-red-600 text-red-700 col-span-2`}>{t("call112")}</a>
        </div>
      )}

      {canCancel && (
        <details className="card">
          <summary className="min-h-8 cursor-pointer text-sm font-semibold text-red-700">{t("cancelBooking")}</summary>
          <p className="mt-2 text-sm text-ink-soft">{t("farmer_cancel")}: {t(v.cancellation_rules.farmer_cancel.fee === "refund" ? "feeBack" : "feeKept")}</p>
          <input className="field mt-2" placeholder={t("reason")} value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} />
          <button disabled={busy || cancelReason.trim().length < 3}
            onClick={() => window.confirm(t("cancelAsk", { rule: t(v.cancellation_rules.farmer_cancel.fee === "refund" ? "feeBack" : "feeKept") }))
              && act("/cancel", { reason: cancelReason.trim() }, t("cancelled"))}
            className={`${btn} mt-2 border border-red-300 text-red-700`}>{t("cancelBooking")}</button>
          {["assigned", "arrived"].includes(v.status) && (
            <button disabled={busy || cancelReason.trim().length < 3}
              onClick={() => act("/cancel", { reason: cancelReason.trim(), kind: "driver_no_show" }, t("searchingAgain"))}
              className="mt-2 min-h-11 w-full text-sm text-ink-soft underline disabled:opacity-50">{t("didNotCome")}</button>
          )}
        </details>
      )}

      {v.driver && stage !== "disputed" && (
        <div className="card">
          {!dispute.open ? (
            <button onClick={() => setDispute((d) => ({ ...d, open: true }))} className="min-h-11 w-full text-left text-sm text-ink-soft underline">{t("report")}</button>
          ) : (
            <>
              <select aria-label={t("report")} className="field" value={dispute.category} onChange={(e) => setDispute((d) => ({ ...d, category: e.target.value }))}>
                {DISPUTES.map((c) => <option key={c} value={c}>{tx(`d_${c}`)}</option>)}
              </select>
              <textarea className="field mt-2 py-3" placeholder={t("whatHappened")} maxLength={2000} value={dispute.description} onChange={(e) => setDispute((d) => ({ ...d, description: e.target.value }))} />
              <button disabled={busy || dispute.description.trim().length < 10} className={`${btn} mt-2 bg-forest text-white`}
                onClick={async () => {
                  if (await act("/disputes", { category: dispute.category, description: dispute.description.trim() }, t("reported")))
                    setDispute({ open: false, category: "damaged", description: "" });
                }}>{t("sendReport")}</button>
            </>
          )}
        </div>
      )}
      <button className="btn-outline" onClick={() => navigate("/transport")}>{t("backLogistics")}</button>
    </div>
  );
}
