import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { MartError, Order, rupees, sellerRequest } from "../lib/martApi";
import { useApp } from "../lib/AppContext";
import { directionsUrl } from "../lib/directions";

// Seller side of Mart orders: accept → pack → ship → deliver. Every rule (order of steps, cash amount, refunds)
// is enforced by the server; this screen only offers the next step. Kannada text is a draft for review.

type SellerOrder = Order & {
  address: { name: string; phone: string; line1: string; line2?: string | null; landmark?: string | null;
    city: string; district: string; state: string; pincode: string };
  seller_payout_paise: number;
  cancel_reason: string | null;
};
type RouteInfo = { available: boolean; reason?: string | null; distance_km?: number; duration_min?: number };

const TEXT = {
  title: ["Orders to fulfil", "ಪೂರೈಸಬೇಕಾದ ಆರ್ಡರ್‌ಗಳು"],
  todo: ["To do", "ಬಾಕಿ"], shipped: ["Shipped", "ಕಳುಹಿಸಲಾಗಿದೆ"], done: ["Closed", "ಮುಗಿದವು"],
  none: ["No orders here.", "ಇಲ್ಲಿ ಆರ್ಡರ್‌ಗಳಿಲ್ಲ."], loading: ["Loading…", "ಲೋಡ್ ಆಗುತ್ತಿದೆ…"],
  refresh: ["Refresh", "ಮತ್ತೆ ನೋಡಿ"],
  deliverTo: ["Deliver to", "ತಲುಪಿಸಬೇಕಾದ ವಿಳಾಸ"], call: ["Call buyer", "ಖರೀದಿದಾರರಿಗೆ ಕರೆ"],
  directions: ["Directions", "ದಾರಿ"], distance: ["Road distance", "ರಸ್ತೆ ದೂರ"],
  noDistance: ["Road distance is not available right now.", "ರಸ್ತೆ ದೂರ ಈಗ ಲಭ್ಯವಿಲ್ಲ."],
  about: ["about", "ಸುಮಾರು"], mins: ["min by road", "ನಿಮಿಷ"],
  pod: ["Pay on Delivery: collect", "ತಲುಪಿಸಿದಾಗ ಪಾವತಿ: ಪಡೆಯಿರಿ"], paid: ["Paid online", "ಆನ್‌ಲೈನ್ ಪಾವತಿಯಾಗಿದೆ"],
  payout: ["Your payout", "ನಿಮಗೆ ಸಿಗುವ ಮೊತ್ತ"],
  accept: ["Accept order", "ಆರ್ಡರ್ ಸ್ವೀಕರಿಸಿ"], reject: ["Reject order", "ಆರ್ಡರ್ ತಿರಸ್ಕರಿಸಿ"],
  pack: ["Mark as packed", "ಪ್ಯಾಕ್ ಆಗಿದೆ ಎಂದು ಗುರುತಿಸಿ"], cancel: ["Cancel order", "ಆರ್ಡರ್ ರದ್ದುಮಾಡಿ"],
  courier: ["Courier or transporter name", "ಕೊರಿಯರ್ ಅಥವಾ ಸಾಗಣೆದಾರರ ಹೆಸರು"], tracking: ["Tracking number", "ಟ್ರ್ಯಾಕಿಂಗ್ ಸಂಖ್ಯೆ"],
  ship: ["Mark as shipped", "ಕಳುಹಿಸಲಾಗಿದೆ ಎಂದು ಗುರುತಿಸಿ"],
  cash: ["I have collected the cash", "ನಾನು ನಗದು ಪಡೆದಿದ್ದೇನೆ"],
  delivered: ["Mark as delivered", "ತಲುಪಿದೆ ಎಂದು ಗುರುತಿಸಿ"],
  why: ["Why? The buyer is refunded in full if they paid.", "ಕಾರಣವೇನು? ಖರೀದಿದಾರರು ಪಾವತಿಸಿದ್ದರೆ ಪೂರ್ಣ ಹಣ ಮರುಪಾವತಿಯಾಗುತ್ತದೆ."],
  confirmReason: ["Confirm", "ಖಚಿತಪಡಿಸಿ"], back: ["Back", "ಹಿಂದೆ"],
} satisfies Record<string, [string, string]>;

const TABS = [
  { key: "todo", statuses: ["confirmed", "accepted", "packed"] },
  { key: "shipped", statuses: ["shipped"] },
  { key: "done", statuses: ["delivered", "cancelled", "return_requested", "returned"] },
] as const;

const secondary = "pill !border-forest !text-forest";
const message = (e: unknown) => (e instanceof MartError ? e.message : "Please try again.");

export default function MartSellerOrders() {
  const { language } = useApp();
  const t = (k: keyof typeof TEXT) => TEXT[k][language === "kn" ? 1 : 0];
  const [orders, setOrders] = useState<SellerOrder[] | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("todo");
  const [error, setError] = useState("");

  const load = useCallback(() => {
    setError("");
    sellerRequest<{ orders: SellerOrder[] }>("/orders").then((r) => setOrders(r.orders)).catch((e) => setError(message(e)));
  }, []);
  useEffect(load, [load]);

  const replace = (o: SellerOrder) => setOrders((list) => list?.map((x) => (x.id === o.id ? o : x)) ?? null);
  const shown = orders?.filter((o) => (TABS.find((x) => x.key === tab)!.statuses as readonly string[]).includes(o.status));

  return (
    <div className="flex flex-col gap-3 p-4 lg:p-8">
      <PageHeader title={t("title")} />
      <div className="no-scrollbar flex gap-2 overflow-x-auto">
        {TABS.map((x) => (
          <button key={x.key} aria-pressed={tab === x.key} onClick={() => setTab(x.key)}
            className={`pill ${tab === x.key ? "!border-forest !bg-forest !text-white" : ""}`}>
            {t(x.key)} ({orders?.filter((o) => (x.statuses as readonly string[]).includes(o.status)).length ?? 0})
          </button>
        ))}
        <button className="pill" onClick={load}>{t("refresh")}</button>
      </div>
      {error && <div role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm">{error}</div>}
      {!orders && !error && <p className="text-sm text-ink-soft">{t("loading")}</p>}
      {shown?.length === 0 && <div className="card"><p className="text-sm text-ink-soft">{t("none")}</p></div>}
      {shown?.map((o) => <OrderCard key={o.id} o={o} t={t} onChange={replace} onStale={load} />)}
    </div>
  );
}

function OrderCard({ o, t, onChange, onStale }: {
  o: SellerOrder; t: (k: keyof typeof TEXT) => string; onChange: (o: SellerOrder) => void; onStale: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [courier, setCourier] = useState("");
  const [tracking, setTracking] = useState("");
  const [cash, setCash] = useState(false);
  const [reason, setReason] = useState<string | null>(null);
  const [route, setRoute] = useState<RouteInfo | null>(null);
  const a = o.address;
  const pod = o.payment_method === "pod";
  const open = ["confirmed", "accepted", "packed", "shipped"].includes(o.status);

  const send = async (path: string, body: object) => {
    setBusy(true); setError("");
    try {
      const r = await sellerRequest<{ order: SellerOrder }>(`/orders/${encodeURIComponent(o.id)}/${path}`, { method: "POST", body: JSON.stringify(body) });
      onChange(r.order);
    } catch (e) {
      setError(message(e));
      // Someone else moved the order (buyer cancelled, double tap): show what it really is now.
      if (e instanceof MartError && e.status === 409) onStale();
    } finally { setBusy(false); }
  };

  const showDistance = () => {
    setBusy(true);
    sellerRequest<RouteInfo>(`/orders/${encodeURIComponent(o.id)}/route`)
      .then(setRoute).catch(() => setRoute({ available: false })).finally(() => setBusy(false));
  };

  return (
    <section className="card flex flex-col gap-2 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="font-semibold">{o.order_number}</p>
          <p className="text-xs text-ink-soft">{new Date(o.created_at).toLocaleString("en-IN")}</p>
        </div>
        <span className="rounded-full bg-cream px-2 py-1 text-xs font-semibold text-forest">{o.status_label}</span>
      </div>
      {o.items.map((i) => <div key={i.product_id} className="flex justify-between"><span>{i.name} × {i.qty}</span><span>{rupees(i.line_total_paise)}</span></div>)}
      <p className="font-semibold">{pod ? `${t("pod")} ${o.total_display}` : `${t("paid")} · ${o.total_display}`}</p>
      <p className="text-xs text-ink-soft">{t("payout")}: {rupees(o.seller_payout_paise)}</p>
      {o.cancel_reason && <p className="text-xs text-ink-soft">{o.cancel_reason}</p>}
      {open && (
        <>
          <p className="mt-1 text-xs font-semibold text-ink-soft">{t("deliverTo")}</p>
          <p>{[a.name, a.line1, a.line2, a.landmark, a.city, a.district, a.state, a.pincode].filter(Boolean).join(", ")}</p>
          <div className="flex flex-wrap gap-2">
            <a className={secondary} href={`tel:${a.phone}`}>{t("call")}</a>
            <a className={secondary} target="_blank" rel="noreferrer"
              href={directionsUrl(null, [a.line1, a.city, a.district, a.state, a.pincode])}>{t("directions")}</a>
            {!route?.available && <button className={secondary} disabled={busy} onClick={showDistance}>{t("distance")}</button>}
          </div>
          {route && <p className="text-xs">{route.available
            ? `${t("distance")}: ${t("about")} ${route.distance_km} km · ${Math.round(route.duration_min || 0)} ${t("mins")}`
            : t("noDistance")}</p>}
        </>
      )}
      {error && <p role="alert" className="rounded-xl bg-red-50 p-2 text-red-700">{error}</p>}

      {reason !== null ? (
        <div className="flex flex-col gap-2">
          <textarea className="field py-2" rows={2} maxLength={300} aria-label={t("why")} placeholder={t("why")} value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="flex gap-2">
            <button className="btn-primary flex-1" disabled={busy || reason.trim().length < 3}
              onClick={() => void send("cancel", { reason: reason.trim() }).then(() => setReason(null))}>{t("confirmReason")}</button>
            <button className={secondary} onClick={() => setReason(null)}>{t("back")}</button>
          </div>
        </div>
      ) : (
        <>
          {o.status === "confirmed" && <button className="btn-primary" disabled={busy} onClick={() => void send("accept", {})}>{t("accept")}</button>}
          {o.status === "accepted" && <button className="btn-primary" disabled={busy} onClick={() => void send("pack", {})}>{t("pack")}</button>}
          {o.status === "packed" && (
            <div className="flex flex-col gap-2">
              <input className="field py-2" maxLength={80} aria-label={t("courier")} placeholder={t("courier")} value={courier} onChange={(e) => setCourier(e.target.value)} />
              <input className="field py-2" maxLength={80} aria-label={t("tracking")} placeholder={t("tracking")} value={tracking} onChange={(e) => setTracking(e.target.value)} />
              <button className="btn-primary" disabled={busy || courier.trim().length < 2 || tracking.trim().length < 3}
                onClick={() => void send("ship", { courier: courier.trim(), tracking_number: tracking.trim() })}>{t("ship")}</button>
            </div>
          )}
          {o.status === "shipped" && (
            <div className="flex flex-col gap-2">
              {pod && <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={cash} onChange={(e) => setCash(e.target.checked)} /> {t("cash")} ({o.total_display})</label>}
              <button className="btn-primary" disabled={busy || (pod && !cash)}
                onClick={() => void send("deliver", pod ? { cod_collected_paise: o.total_paise } : {})}>{t("delivered")}</button>
            </div>
          )}
          {["confirmed", "accepted", "packed"].includes(o.status) && (
            <button className={`${secondary} self-start`} disabled={busy} onClick={() => setReason("")}>{t(o.status === "confirmed" ? "reject" : "cancel")}</button>
          )}
        </>
      )}
    </section>
  );
}
