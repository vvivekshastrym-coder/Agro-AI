import { tr } from "../lib/tr";
import { PageHeader } from "../components/PageHeader";
import { Icon } from "../components/Icon";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  Address, Cart, MartError, Order, Quote, Ticket, addAddress, cancelOrder, createTicket, fetchAddresses, fetchCart,
  fetchOrder, fetchOrders, fetchQuote, fetchTicket, fetchTickets, placeOrder, replyTicket, requestReturn, rupees,
  setCartQty, verifyPayment, PaymentStart, Invoice, fetchInvoice,
} from "../lib/martApi";

// Agro AI Mart (Phase 2) — cart, checkout, orders and help in the app. Same server rules as the website:
// totals come from the server, checkout carries an idempotency key, payment is confirmed only server-side.
const box = "card";
const inputCls = "field py-2";
const primary = "btn-primary";
const secondary = "pill !border-forest !text-forest";

function Nav({ title }: { title: string }) {
  return <div className="flex flex-col gap-3">
    <PageHeader title={title} />
    <div className="no-scrollbar flex gap-2 overflow-x-auto">
      <Link to="/mart" className="pill">{tr("Mart")}</Link><Link to="/mart/cart" className="pill">{tr("Cart")}</Link><Link to="/mart/orders" className="pill">{tr("My orders")}</Link><Link to="/mart/help" className="pill">{tr("Help")}</Link>
    </div>
  </div>;
}

function Problem({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as MartError;
  return <div role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm">
    {e.status === 401 ? tr("Please sign in to order from Agro AI Mart.") : e.message}</div>;
}

const newKey = () => (typeof globalThis.crypto?.randomUUID === "function" ? crypto.randomUUID() : `k${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`);

type CashfreeSdk = { checkout: (o: { paymentSessionId: string; redirectTarget: string }) => Promise<unknown> };
type CashfreeFactory = (o: { mode: string }) => CashfreeSdk;
function loadCashfree(): Promise<CashfreeFactory> {
  const w = window as unknown as { Cashfree?: CashfreeFactory };
  if (w.Cashfree) return Promise.resolve(w.Cashfree);
  return new Promise((ok, bad) => {
    const s = document.createElement("script");
    s.src = "https://sdk.cashfree.com/js/v3/cashfree.js";
    s.onload = () => (w.Cashfree ? ok(w.Cashfree) : bad(new Error(tr("Payment window could not be opened."))));
    s.onerror = () => bad(new Error(tr("Payment window could not be opened.")));
    document.head.appendChild(s);
  });
}

// ─── Cart & checkout ─────────────────────────────────────────────────────────
function CartScreen() {
  const nav = useNavigate();
  const [cart, setCart] = useState<Cart | null>(null);
  const [addresses, setAddresses] = useState<Address[]>([]);
  const [addressId, setAddressId] = useState("");
  const [quote, setQuote] = useState<Quote | null>(null);
  const [method, setMethod] = useState<"online" | "pod" | "">("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ name: "", phone: "", line1: "", city: "", district: "", state: "", pincode: "" });
  const key = useRef(newKey());

  const load = useCallback(() => {
    setError(null);
    Promise.all([fetchCart(), fetchAddresses()]).then(([c, a]) => { setCart(c && Array.isArray((c as any).items) ? c : null); setAddresses(Array.isArray(a?.addresses) ? a.addresses : []); }).catch(setError);
  }, []);
  useEffect(load, [load]);

  const getQuote = (id: string) => {
    setAddressId(id); setQuote(null); setMethod(""); key.current = newKey();
    fetchQuote(id).then(r => setQuote(r.quote)).catch(setError);
  };
  const changeQty = (pid: string, qty: number) => setCartQty(pid, qty).then(c => { setCart(c); if (addressId) getQuote(addressId); }).catch(setError);
  const saveAddress = () => addAddress(form).then(() => { setForm({ name: "", phone: "", line1: "", city: "", district: "", state: "", pincode: "" }); load(); }).catch(setError);

  const pay = async (orderId: string, orderNumber: string, p: PaymentStart) => {
    try {
      void orderNumber;
      const Cashfree = await loadCashfree();
      // The modal resolves when the customer finishes or closes it. Either way the SERVER asks Cashfree for the
      // real status; the browser result is never trusted (the webhook also confirms it).
      await Cashfree({ mode: p.mode }).checkout({ paymentSessionId: p.payment_session_id, redirectTarget: "_modal" }).catch(() => undefined);
      await verifyPayment(orderId, p.gateway_order_id).catch(() => undefined);
    } catch { /* fall through: the order page shows the real status */ }
    nav(`/mart/orders/${orderId}`);
  };

  const place = async () => {
    if (!quote || !method) return;
    setBusy(true); setError(null);
    try {
      const r = await placeOrder({ address_id: addressId, payment_method: method, expected_total_paise: quote.total_paise }, key.current);
      if (r.payment) await pay(r.order.id, r.order.order_number, r.payment);
      else nav(`/mart/orders/${r.order.id}`);
    } catch (e) {
      setError(e);
      const code = (e as MartError).code;
      if (code === "PRICE_CHANGED" || code === "TOTAL_CHANGED") { load(); getQuote(addressId); }
    } finally { setBusy(false); }
  };

  if (!cart) return <div className="flex flex-col gap-3 p-4"><Nav title={tr("Your cart")} /><Problem error={error} />{!error && <p className="text-sm text-ink-soft">{tr("Loading…")}</p>}</div>;
  return <div className="flex flex-col gap-4 p-4 lg:p-8">
    <Nav title={tr("Your cart")} />
    <Problem error={error} />
    {cart.items.length === 0 ? <div className={box}><p className="text-sm text-ink-soft">{tr("Your cart is empty.")}</p></div> : <>
      <section className={box}>
        <p className="text-xs text-ink-soft">{tr("Sold by")}{" "}{cart.seller?.business_name}{tr(". One order holds products from one seller.")}</p>
        {cart.items.map(it => <div key={it.product_id} className="mt-2 flex items-center justify-between gap-2 text-sm">
          <div>{it.name}{it.price_changed && <span className="ml-1 text-amber-700">{tr("(price now")}{" "}{rupees(it.unit_price_paise)})</span>}
            {it.problem && <span className="ml-1 text-red-700">({it.problem.replace(/_/g, " ")})</span>}</div>
          <div className="flex items-center gap-2">
            <div className="flex items-center rounded-full border border-line">
              <button type="button" aria-label={tr("One less {n}", it.name)} className="h-10 w-10 text-lg" onClick={() => void changeQty(it.product_id, it.qty - 1)}>−</button>
              <span className="min-w-6 text-center font-semibold">{it.qty}</span>
              <button type="button" aria-label={tr("One more {n}", it.name)} className="h-10 w-10 text-lg" disabled={it.qty >= 999} onClick={() => void changeQty(it.product_id, it.qty + 1)}>+</button>
            </div>
            <span className="w-20 text-right">{rupees(it.line_total_paise)}</span></div></div>)}
        <p className="mt-2 text-right font-semibold">{tr("Items")}{" "}{cart.items_total_display}</p>
      </section>
      <section className={box}>
        <h2 className="font-semibold">{tr("Delivery address")}</h2>
        {addresses.map(a => <label key={a.id} className="mt-2 flex items-start gap-2 text-sm">
          <input type="radio" name="addr" disabled={!a.serviceability.serviceable} checked={addressId === a.id} onChange={() => getQuote(a.id)} />
          <span>{[a.name, a.line1, a.city, a.state, a.pincode].join(", ")}{!a.serviceability.serviceable && <span className="text-ink-soft">{" "}{tr("— delivery not available yet")}</span>}</span></label>)}
        <details className="mt-2"><summary className="text-sm font-semibold text-forest">{tr("Add an address")}</summary>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">{(Object.keys(form) as (keyof typeof form)[]).map(k =>
            <input key={k} className={inputCls} placeholder={k === "line1" ? tr("House / street") : k[0].toUpperCase() + k.slice(1)} aria-label={k}
              inputMode={k === "phone" || k === "pincode" ? "numeric" : undefined} value={form[k]} onChange={e => setForm({ ...form, [k]: e.target.value })} />)}</div>
          <button className={`${secondary} mt-2`} onClick={() => void saveAddress()}>{tr("Save address")}</button></details>
      </section>
      {quote && <section className={box}>
        <h2 className="font-semibold">{tr("Order summary")}</h2>
        {quote.price_changes.length > 0 && <p className="text-sm text-amber-800">{tr("Some prices changed since you added them. This total uses today's prices.")}</p>}
        <p className="text-sm">{tr("Items")}{" "}{rupees(quote.items_total_paise)}{" "}{tr("· Delivery")}{" "}{rupees(quote.delivery_fee_paise)}{quote.eta_days ? " " + tr("· about {n} days", quote.eta_days) : ""}</p>
        <p className="text-lg font-bold">{tr("Total")}{" "}{quote.total_display}</p>
        <p className="text-xs text-ink-soft">{tr("Prices include GST (")}{rupees(quote.gst_included_paise)}).</p>
        <div className="mt-2 flex flex-col gap-1 text-sm">
          <label><input type="radio" name="pm" disabled={!quote.payment_methods.online} checked={method === "online"} onChange={() => setMethod("online")} />{" "}{tr("Pay online")}{!quote.payment_methods.online && " (not available for this seller yet)"}</label>
          <label><input type="radio" name="pm" disabled={!quote.payment_methods.pod} checked={method === "pod"} onChange={() => setMethod("pod")} />{" "}{tr("Pay on Delivery")}{!quote.payment_methods.pod && " (not available for this PIN or amount)"}</label>
        </div>
        <button className={`${primary} mt-3 w-full`} disabled={!method || busy} onClick={() => void place()}>{busy ? tr("Placing order…") : tr("Place order")}</button>
      </section>}
    </>}
  </div>;
}

// ─── Orders ──────────────────────────────────────────────────────────────────
function OrdersScreen() {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => { fetchOrders().then(r => setOrders(Array.isArray(r?.orders) ? r.orders : [])).catch(setError); }, []);
  return <div className="flex flex-col gap-3 p-4 lg:p-8"><Nav title={tr("My orders")} />
    <Problem error={error} />
    {orders?.length === 0 && <div className={box}><p className="text-sm text-ink-soft">{tr("You have not placed any orders yet.")}</p></div>}
    {orders?.map(o => <Link key={o.id} to={`/mart/orders/${o.id}`} className={box}>
      <div className="font-semibold">{o.order_number} · {o.status_label}</div>
      <div className="text-xs text-ink-soft">{new Date(o.created_at).toLocaleString("en-IN")} · {o.total_display} · {o.items.length}{" "}{tr("item(s)")}</div></Link>)}
  </div>;
}

function InvoiceSection({ orderId, number }: { orderId: string; number: string }) {
  const [inv, setInv] = useState<Invoice | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const open = () => {
    setBusy(true); setError(null);
    fetchInvoice(orderId).then(r => setInv(r.invoice)).catch(setError).finally(() => setBusy(false));
  };
  if (!inv) return <section className={box}>
    <p className="text-xs text-ink-soft">Invoice · ಇನ್‌ವಾಯ್ಸ್ {number}</p>
    <Problem error={error} />
    <button className={`${secondary} mt-2`} disabled={busy} onClick={open}>{busy ? tr("Loading…") : "View invoice · ಇನ್‌ವಾಯ್ಸ್ ನೋಡಿ"}</button>
  </section>;
  const p = inv.platform;
  const row = (label: string, value: string, bold = false) =>
    <div className={`flex justify-between gap-3 ${bold ? "font-semibold" : ""}`}><span>{label}</span><span className="shrink-0">{value}</span></div>;
  return <section className={`${box} flex flex-col gap-2 text-sm`}>
    <h2 className="font-semibold">{inv.title} · ಇನ್‌ವಾಯ್ಸ್</h2>
    <p className="break-all text-xs text-ink-soft">{inv.invoice_number} · {new Date(inv.issued_at).toLocaleDateString("en-IN")} · Order {inv.totals.order_number}</p>
    <div><p className="font-semibold">Sold by · ಮಾರಾಟಗಾರ</p><p>{inv.seller.legal_name} ({inv.seller.business_name})</p>
      <p className="text-ink-soft">{inv.seller.address}</p>{inv.seller.gstin && <p>GSTIN {inv.seller.gstin}</p>}</div>
    <div><p className="font-semibold">Billed to · ಖರೀದಿದಾರ</p>
      <p>{["name", "line1", "line2", "city", "district", "state", "pincode"].map(k => inv.buyer[k]).filter(Boolean).join(", ")}</p></div>
    {inv.lines.map((l, n) => <div key={n} className="border-t border-line pt-2">
      {row(`${l.name} × ${l.qty}`, rupees(l.total_paise))}
      <p className="text-xs text-ink-soft">{rupees(l.unit_price_paise)} / {l.unit}{l.hsn_code ? ` · HSN ${l.hsn_code}` : ""} · Taxable {rupees(l.taxable_paise)} · GST {l.gst_rate_bps / 100}% ({inv.supply_type === "intra"
        ? `CGST ${rupees(l.cgst_paise)} + SGST ${rupees(l.sgst_paise)}` : `IGST ${rupees(l.igst_paise)}`})</p>
    </div>)}
    <div className="border-t border-line pt-2">
      {row("Items · ವಸ್ತುಗಳು", rupees(inv.totals.items_total_paise))}
      {row("Delivery · ವಿತರಣೆ", rupees(inv.totals.delivery_fee_paise))}
      {row("Total · ಒಟ್ಟು", rupees(inv.totals.grand_total_paise), true)}
      <p className="text-xs text-ink-soft">Includes GST {rupees(inv.totals.tax_total_paise)}.</p>
    </div>
    {p?.platform_legal_name && <p className="text-xs text-ink-soft">{p.platform_legal_name}{p.platform_gstin ? ` · GSTIN ${p.platform_gstin}` : ""}{p.platform_address ? ` · ${p.platform_address}` : ""}</p>}
    {p?.invoice_footer && <p className="text-xs text-ink-soft">{p.invoice_footer}</p>}
  </section>;
}

function OrderScreen() {
  const { id = "" } = useParams();
  const [o, setO] = useState<Order | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => { fetchOrder(id).then(r => setO(r?.order ? { ...r.order, timeline: r.order.timeline || [], items: r.order.items || [], refunds: r.order.refunds || [] } : null)).catch(setError); }, [id]);
  useEffect(load, [load]);
  const act = (fn: (id: string, reason: string) => Promise<{ order: Order }>, label: string) => {
    const reason = window.prompt(label)?.trim();
    if (!reason || reason.length < 3) return;
    fn(id, reason).then(r => setO(r?.order ? { ...r.order, timeline: r.order.timeline || [], items: r.order.items || [], refunds: r.order.refunds || [] } : null)).catch(setError);
  };
  if (!o) return <div className="flex flex-col gap-3 p-4"><Nav title={tr("Order")} /><Problem error={error} /></div>;
  return <div className="flex flex-col gap-3 p-4 lg:p-8"><Nav title={tr("Order {n}", o.order_number)} />
    <Problem error={error} />
    <div className="rounded-[18px] bg-forest p-4 text-cream">
      <p className="text-xs opacity-85">{tr("Order status")}</p>
      <p className="font-display text-xl font-bold">{o.status_label}</p>
    </div>
    <ol className="card flex flex-col gap-2.5">{o.timeline.map((e, n) => <li key={n} className="flex items-start gap-3">
      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-forest text-white"><Icon name="check" size={14} /></span>
      <span><span className="block text-sm font-semibold">{e.label}</span><span className="text-xs text-ink-soft">{new Date(e.at).toLocaleString("en-IN")}</span></span></li>)}</ol>
    <section className={box}>
      <p className="text-sm">{o.payment_method === "pod" ? tr("Pay on Delivery") : tr("Online payment")} ({o.payment_status.replace(/_/g, " ")})</p>
      {o.status === "pending_payment" && o.reservation_expires_at && <p className="text-xs text-amber-800">{tr("Complete payment before")}{" "}{new Date(o.reservation_expires_at).toLocaleTimeString("en-IN")}{" "}{tr("or the items are released.")}</p>}
      {o.items.map(i => <div key={i.product_id} className="mt-1 flex justify-between text-sm"><span>{i.name} × {i.qty}</span><span>{rupees(i.line_total_paise)}</span></div>)}
      <div className="mt-1 flex justify-between text-sm"><span>{tr("Delivery")}</span><span>{rupees(o.delivery_fee_paise)}</span></div>
      <div className="mt-1 flex justify-between font-semibold"><span>{tr("Total (incl. GST")}{" "}{rupees(o.gst_included_paise)})</span><span>{o.total_display}</span></div>
      {o.delivery?.tracking_number && <p className="mt-2 text-sm">{tr("Shipped via")}{" "}{o.delivery.courier} · {o.delivery.tracking_number}</p>}
      {o.refunds.map((r, n) => <p key={n} className="text-sm">{tr("Refund")}{" "}{rupees(r.amount_paise)} ({r.status.replace(/_/g, " ")})</p>)}
      <div className="mt-3 flex flex-wrap gap-2">
        {o.can_cancel && <button className={secondary} onClick={() => act(cancelOrder, tr("Why are you cancelling? Paid amounts are refunded."))}>{tr("Cancel order")}</button>}
        {o.can_return && <button className={secondary} onClick={() => act(requestReturn, tr("What is wrong with the item?"))}>{tr("Request return")}</button>}
        <Link className={secondary} to={`/mart/help?order=${o.id}`}>{tr("Get help")}</Link>
      </div>
    </section>
    {o.invoice_number && <InvoiceSection key={o.id} orderId={o.id} number={o.invoice_number} />}
  </div>;
}

// ─── Help ────────────────────────────────────────────────────────────────────
function HelpScreen() {
  const orderId = new URLSearchParams(window.location.search).get("order") || undefined;
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [open, setOpen] = useState<Ticket | null>(null);
  const [form, setForm] = useState({ topic: "order", subject: "", message: "" });
  const [reply, setReply] = useState("");
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => { fetchTickets().then(r => setTickets(Array.isArray(r?.tickets) ? r.tickets : [])).catch(setError); }, []);
  useEffect(load, [load]);
  const send = () => createTicket({ ...form, ...(orderId ? { order_id: orderId } : {}) })
    .then(r => { setOpen(r.ticket); setForm({ topic: "order", subject: "", message: "" }); load(); }).catch(setError);
  return <div className="flex flex-col gap-3 p-4 lg:p-8"><Nav title={tr("Help and support")} />
    <Problem error={error} />
    {open ? <section className={box}>
      <button className="text-sm text-forest underline" onClick={() => setOpen(null)}>{tr("← All requests")}</button>
      <h2 className="mt-2 font-semibold">{open.ticket_number} — {open.subject}</h2>
      {open.messages?.map((m, n) => <p key={n} className={`mt-2 rounded-lg p-2 text-sm ${m.author === "admin" ? "bg-cream" : "bg-white border border-line"}`}>
        <b>{m.author === "admin" ? tr("Agro AI support") : tr("You")}</b><br /><span className="whitespace-pre-wrap">{m.body}</span></p>)}
      {open.status !== "closed" && <><textarea className={`${inputCls} mt-2`} rows={3} aria-label={tr("Your reply")} value={reply} onChange={e => setReply(e.target.value)} />
        <button className={`${primary} mt-2`} disabled={!reply.trim()} onClick={() => replyTicket(open.id, reply).then(r => { setOpen(r.ticket); setReply(""); }).catch(setError)}>{tr("Send")}</button></>}
    </section> : <>
      <section className={box}>
        <h2 className="font-semibold">{tr("New request")}{orderId ? " about this order" : ""}</h2>
        <select className={`${inputCls} mt-2`} aria-label={tr("Topic")} value={form.topic} onChange={e => setForm({ ...form, topic: e.target.value })}>
          <option value="order">{tr("Order")}</option><option value="payment">{tr("Payment")}</option><option value="return">{tr("Return / refund")}</option><option value="product">{tr("Product")}</option><option value="other">{tr("Other")}</option></select>
        <input className={`${inputCls} mt-2`} placeholder={tr("Subject")} maxLength={150} value={form.subject} onChange={e => setForm({ ...form, subject: e.target.value })} />
        <textarea className={`${inputCls} mt-2`} rows={4} placeholder={tr("Tell us what happened")} maxLength={3000} value={form.message} onChange={e => setForm({ ...form, message: e.target.value })} />
        <button className={`${primary} mt-2`} disabled={form.subject.trim().length < 3 || form.message.trim().length < 5} onClick={() => void send()}>{tr("Send")}</button>
      </section>
      {tickets.map(t => <button key={t.id} className={`${box} text-left`} onClick={() => fetchTicket(t.id).then(r => setOpen(r.ticket)).catch(setError)}>
        <b>{t.ticket_number}</b> · {t.subject} <span className="text-xs text-ink-soft">{t.status.replace(/_/g, " ")}</span></button>)}
    </>}
  </div>;
}

export function MartCart() { return <CartScreen />; }
export function MartOrderList() { return <OrdersScreen />; }
export function MartOrderDetail() { return <OrderScreen />; }
export function MartHelp() { return <HelpScreen />; }
