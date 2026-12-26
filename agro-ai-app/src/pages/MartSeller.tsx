import { tr } from "../lib/tr";
import { PageHeader } from "../components/PageHeader";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { MartCategory, MartError, mediaUrl, sellerRequest, uploadSellerFile } from "../lib/martApi";
import { useAuth } from "../lib/useAuth";

type Seller = { id: string; seller_code: string; seller_type: string; status: string; status_reason?: string | null;
  business_name: string; mobile: string; mobile_verified: boolean };
type SellerData = { seller: Seller | null; documents: { id: string; doc_type: string; status: string; reject_reason?: string }[];
  licences: { id: string; licence_type: string; licence_number: string; status: string }[];
  categories: { category_id: string; status: string; reason?: string }[]; missing_documents: string[] };
type Category = MartCategory & { allowed_for_my_type: boolean; publishing_enabled: boolean; required_documents: string[];
  schema: { key: string; label: string; type: string; required: boolean; options?: string[] }[]; permission: string | null };
type Product = { id: string; name: string; brand?: string | null; status: string; review_reason?: string | null; category_id: string;
  price_paise: number; stock_qty: number; unit: string; photos: { id: string; status: string; is_primary: boolean; reject_reason?: string | null }[] };

const input = "field mt-1 py-2";
const button = "btn-primary";
const secondary = "pill !border-forest !text-forest";
const docLabels: Record<string, string> = { id_proof: "Identity proof", address_proof: "Business address proof", gst_certificate: "GST certificate",
  pan_card: "PAN card", bank_proof: "Bank proof", fertilizer_licence: "Fertiliser dealer licence", seed_licence: "Seed licence",
  pesticide_licence: "Pesticide licence", fssai_licence: "FSSAI licence", other_licence: "Other licence", claim_evidence: "Product claim evidence" };

function message(error: unknown) { return error instanceof MartError ? error.message : (error as Error)?.message || "Please try again."; }
function Status({ value }: { value?: string | null }) { return <span className="rounded-full bg-cream px-2 py-1 text-xs font-semibold capitalize text-forest">{tr((value || "unknown").replace(/_/g, " "))}</span>; }

export default function MartSeller() {
  const { user, status } = useAuth();
  const [data, setData] = useState<SellerData | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [selectedCategory, setSelectedCategory] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [form, setForm] = useState({ seller_type: "general", legal_name: "", business_name: "", contact_name: "", email: user?.email || "",
    mobile: user?.phone || "", otp: "", address_line: "", village_city: "", district: "", state: "Karnataka", pincode: "",
    gstin: "", pan: "", upi_id: "", accept_seller_terms: false, declare_information_true: false });
  const [productForm, setProductForm] = useState({ name: "", brand: "", description: "", unit: "piece", pack_size: "", price: "", mrp: "", stock: "0" });
  const [attrs, setAttrs] = useState<Record<string, string>>({});

  const refresh = useCallback(async () => {
    setError("");
    try {
      const seller = await sellerRequest<SellerData>("/me");
      setData(seller);
      if (seller.seller) {
        const [catResult, prodResult] = await Promise.all([
          sellerRequest<{ categories: Category[] }>("/categories"),
          sellerRequest<{ products: Product[] }>("/products"),
        ]);
        setCategories(catResult.categories);
        setProducts(prodResult.products);
      }
    } catch (e) { setError(message(e)); }
  }, []);

  useEffect(() => { if (status === "signedIn") void refresh(); }, [status, refresh]);
  const category = useMemo(() => categories.find(c => c.id === selectedCategory), [categories, selectedCategory]);
  const setField = (key: string, value: string | boolean) => setForm(current => ({ ...current, [key]: value }));
  const run = async (task: () => Promise<unknown>, success: string) => {
    setBusy(true); setError(""); setNotice("");
    try { await task(); setNotice(tr(success)); await refresh(); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  };

  if (status === "loading") return <div className="p-6" role="status">{tr("Checking sign-in…")}</div>;
  if (status !== "signedIn") return <div className="m-4 rounded-2xl border border-line bg-white p-5">
    <h1 className="text-xl font-semibold text-forest">{tr("Sell on Agro AI Mart")}</h1><p className="my-2 text-sm">{tr("Sign in to apply as a seller and manage approved products.")}</p>
    <Link className="text-sm font-semibold text-forest underline" to="/">{tr("Go to sign in")}</Link></div>;

  const createProduct = () => run(async () => {
    if (!category) throw new Error(tr("Choose a category first."));
    const typedAttrs = Object.fromEntries(Object.entries(attrs).filter(([, v]) => v !== "").map(([key, value]) => {
      const type = category.schema.find(field => field.key === key)?.type;
      return [key, type === "number" ? Number(value) : type === "boolean" ? value === "true" : value];
    }));
    const payload = { category_id: category.id, name: productForm.name.trim(), brand: productForm.brand.trim() || null,
      description: productForm.description.trim() || null, unit: productForm.unit, pack_size: productForm.pack_size.trim() || null,
      attributes: typedAttrs, claims: [],
      price_paise: Math.round(Number(productForm.price) * 100), mrp_paise: productForm.mrp ? Math.round(Number(productForm.mrp) * 100) : null,
      stock_qty: Math.max(0, Number(productForm.stock) || 0) };
    const created = await sellerRequest<Product>("/products", { method: "POST", body: JSON.stringify(payload) });
    const fileInput = document.getElementById("mart-seller-photos") as HTMLInputElement | null;
    const files = Array.from(fileInput?.files || []);
    if (files.length) for (const file of files) await uploadSellerFile(`/seller/products/${created.id}/photos`, "file", file);
    setProductForm({ name: "", brand: "", description: "", unit: "piece", pack_size: "", price: "", mrp: "", stock: "0" });
    setAttrs({});
  }, "Draft product saved. Add any missing details and submit it for review.");

  return <div className="flex flex-col gap-3.5 p-4 lg:p-8">
    <PageHeader title={data?.seller ? data.seller.business_name : tr("Sell on Agro AI Mart")} />
    <p className="text-sm text-ink-soft">{tr("Applications, category access, and product reviews are handled by Agro AI. Unapproved products are never published.")}</p>
    {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>}
    {notice && <div role="status" className="rounded-xl border border-green-200 bg-green-50 p-3 text-sm text-green-900">{notice}</div>}
    {!data?.seller ? <section className="card">
      <h2 className="section-title">{tr("Seller application")}</h2>
      <p className="my-2 text-xs text-ink-soft">{tr("Your registration is reviewed before you can list products. Documents stay private.")}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-xs">{tr("Seller type")}<select className={input} value={form.seller_type} onChange={e => setField("seller_type", e.target.value)}>
          <option value="general">{tr("General agro seller")}</option><option value="fertilizer_only">{tr("Fertiliser only seller")}</option></select></label>
        {([ ["legal_name","Legal name"],["business_name","Business name"],["contact_name","Contact person"],["email","Email"],
          ["address_line","Business address"],["village_city","Village / city"],["district","District"],["state","State"],["pincode","PIN code"],
          ["gstin","GSTIN (if applicable)"],["pan","PAN"],["upi_id","UPI ID for future settlements"] ] as const).map(([key,label]) =>
          <label key={key} className="text-xs">{tr(label)}<input className={input} value={form[key]} maxLength={key === "pincode" ? 6 : undefined}
            inputMode={key === "pincode" ? "numeric" : undefined} onChange={e => setField(key, key === "pincode" ? e.target.value.replace(/\D/g, "") : e.target.value)} /></label>)}
        <div className="sm:col-span-2"><label className="text-xs">{tr("Mobile number")}<input className={input} value={form.mobile} onChange={e => { setField("mobile", e.target.value); setOtpSent(false); setField("otp", ""); }} /></label>
          <div className="mt-2 flex gap-2"><button type="button" className={secondary} disabled={busy} onClick={() => void run(() => sellerRequest("/phone/send-otp", { method: "POST", body: JSON.stringify({ phone: form.mobile }) }), "SMS verification sent.").then(() => setOtpSent(true))}>{tr("Send verification code")}</button>
          {otpSent && <input aria-label={tr("SMS verification code")} className="field !w-40" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={form.otp} onChange={e => setField("otp", e.target.value.replace(/\D/g, ""))} placeholder={tr("6-digit code")} />}</div></div>
      </div>
      <label className="mt-3 flex items-start gap-2 text-xs"><input type="checkbox" checked={form.accept_seller_terms} onChange={e => setField("accept_seller_terms", e.target.checked)} />{tr("I accept the seller terms.")}</label>
      <label className="mt-2 flex items-start gap-2 text-xs"><input type="checkbox" checked={form.declare_information_true} onChange={e => setField("declare_information_true", e.target.checked)} />{tr("I confirm that the details and documents are accurate.")}</label>
      <button type="button" disabled={busy} className={`${button} mt-4`} onClick={() => void run(() => sellerRequest("/register", { method: "POST", body: JSON.stringify({ ...form,
        email: form.email || null, mobile: form.mobile, otp: form.otp,
        gstin: form.gstin || null, pan: form.pan || null, upi_id: form.upi_id || null, licences: [] }) }), "Application created. Upload the required documents below, then submit it for review.")}>{tr("Create seller application")}</button>
    </section> : <>
      <section className="card">
        <div className="flex flex-wrap items-center justify-between gap-2"><div><h2 className="section-title">{data.seller.business_name}</h2><p className="text-xs text-ink-soft">{tr("Seller ID")}{" "}{data.seller.seller_code} · {data.seller.seller_type.replace(/_/g, " ")}</p></div><Status value={data.seller.status} /></div>
        {data.seller.status_reason && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm">{tr("Review feedback:")}{" "}{data.seller.status_reason}</p>}
        <h3 className="mt-4 text-sm font-semibold">{tr("Private verification documents")}</h3>
        <div className="mt-2 grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
          <select id="mart-seller-doc-type" className={input}>{Object.entries(docLabels).map(([key,label]) => <option value={key} key={key}>{tr(label)}</option>)}</select>
          <input id="mart-seller-doc-file" type="file" accept="image/jpeg,image/png,image/webp,application/pdf" className={input} />
          <button disabled={busy} className={secondary} onClick={() => { const file = (document.getElementById("mart-seller-doc-file") as HTMLInputElement).files?.[0]; const kind = (document.getElementById("mart-seller-doc-type") as HTMLSelectElement).value; if (!file) { setError(tr("Choose a document to upload.")); return; } void run(() => uploadSellerFile("/seller/me/documents", "file", file, { doc_type: kind }), "Document uploaded privately."); }}>{tr("Upload document")}</button>
        </div>
        <div className="mt-2 flex flex-wrap gap-2">{data.documents.map(d => <span key={d.id} className="rounded bg-cream px-2 py-1 text-xs">{docLabels[d.doc_type] || d.doc_type}: {d.status}{d.reject_reason ? ` · ${d.reject_reason}` : ""}</span>)}</div>
        {data.missing_documents.length > 0 && <p className="mt-2 text-xs text-amber-800">{tr("Still needed:")}{" "}{data.missing_documents.map(d => docLabels[d] || d).join(", ")}</p>}
        <LicenceForm busy={busy} run={run} documents={data.documents} />
        {data.licences.length > 0 && <p className="mt-2 text-xs text-ink-soft">{tr("Licences:")}{" "}{data.licences.map(l => `${l.licence_type.replace(/_/g, " ")} (${l.status})`).join(" · ")}</p>}
        <button disabled={busy || !["draft","needs_info"].includes(data.seller.status)} className={`${button} mt-4`} onClick={() => void run(() => sellerRequest("/me/submit", { method: "POST" }), "Seller application submitted for review.")}>{tr("Submit application for review")}</button>
      </section>
      <section className="card">
        <h2 className="section-title">{tr("Category permissions")}</h2><p className="my-1 text-xs text-ink-soft">{tr("Request eligible categories. Admin approval is required before listing.")}</p>
        <div className="flex flex-col gap-2">{categories.map(c => <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-line py-2 text-sm">
          <span>{c.icon} {c.name}{!c.publishing_enabled ? tr("· listing intake paused") : ""}</span><Status value={c.permission || "not requested"} />
          {!c.permission && c.allowed_for_my_type && <button className={secondary} disabled={busy || !c.publishing_enabled} onClick={() => void run(() => sellerRequest("/me/categories", { method: "POST", body: JSON.stringify({ category_id: c.id }) }), "Category permission requested.")}>{tr("Request access")}</button>}
        </div>)}</div>
      </section>
      {data.seller.status === "approved" && <>
        <Link to="/mart/seller/orders" className="btn-primary block text-center">{tr("Orders to fulfil · ಆರ್ಡರ್‌ಗಳು")}</Link>
        <div className="grid grid-cols-2 gap-2.5">
          <div className="card !p-3"><p className="text-xs text-ink-soft">{tr("Listings")}</p><p className="font-display text-2xl font-bold">{products.length}</p></div>
          <div className="card !p-3"><p className="text-xs text-ink-soft">{tr("Live in Mart")}</p><p className="font-display text-2xl font-bold">{products.filter(p => p.status === "approved").length}</p></div>
        </div>
        <section className="card"><h2 className="section-title">{tr("Products")}</h2>
          {products.length ? <div className="mt-3 flex flex-col gap-3">{products.map(p => <SellerProduct key={p.id} product={p} busy={busy} run={run} refresh={refresh} />)}</div> : <p className="mt-2 text-sm text-ink-soft">{tr("You have no products yet.")}</p>}
        </section>
        <section className="card"><h2 className="section-title">{tr("Create a product draft")}</h2><p className="my-1 text-xs text-ink-soft">{tr("Use actual product photos and verified details. The listing stays private until photo and product review are complete.")}</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs sm:col-span-2">{tr("Approved category")}<select className={input} value={selectedCategory} onChange={e => { setSelectedCategory(e.target.value); setAttrs({}); }}><option value="">{tr("Choose category")}</option>{categories.filter(c => c.permission === "approved" && c.publishing_enabled && c.allowed_for_my_type).map(c => <option value={c.id} key={c.id}>{c.name}</option>)}</select></label>
            <Field label={tr("Product name")} value={productForm.name} set={v => setProductForm({ ...productForm, name: v })} />
            <Field label={tr("Brand")} value={productForm.brand} set={v => setProductForm({ ...productForm, brand: v })} />
            <Field label={tr("Price (₹)")} type="number" value={productForm.price} set={v => setProductForm({ ...productForm, price: v })} />
            <Field label={tr("MRP (₹, optional)")} type="number" value={productForm.mrp} set={v => setProductForm({ ...productForm, mrp: v })} />
            <Field label={tr("Available stock")} type="number" value={productForm.stock} set={v => setProductForm({ ...productForm, stock: v })} />
            <label className="text-xs">{tr("Unit")}<select className={input} value={productForm.unit} onChange={e => setProductForm({ ...productForm, unit: e.target.value })}>{["kg","g","l","ml","piece","packet","bag","bottle","box","dozen","bunch","set"].map(v => <option key={v}>{v}</option>)}</select></label>
            <Field label={tr("Pack size")} value={productForm.pack_size} set={v => setProductForm({ ...productForm, pack_size: v })} />
            <label className="text-xs sm:col-span-2">{tr("Description")}<textarea className={input} rows={3} maxLength={4000} value={productForm.description} onChange={e => setProductForm({ ...productForm, description: e.target.value })} /></label>
            {category?.schema.map(f => <label key={f.key} className="text-xs">{f.label}{f.required ? " *" : ""}
              {f.options ? <select className={input} value={attrs[f.key] || ""} onChange={e => setAttrs({ ...attrs, [f.key]: e.target.value })}><option value="">{tr("Choose…")}</option>{f.options.map(o => <option key={o}>{o}</option>)}</select>
                : f.type === "boolean" ? <select className={input} value={attrs[f.key] || ""} onChange={e => setAttrs({ ...attrs, [f.key]: e.target.value })}><option value="">{tr("Choose…")}</option><option value="true">{tr("Yes")}</option><option value="false">{tr("No")}</option></select>
                  : <input className={input} type={f.type === "date" ? "date" : f.type === "number" ? "number" : "text"} value={attrs[f.key] || ""} onChange={e => setAttrs({ ...attrs, [f.key]: e.target.value })} />}</label>)}
            <label className="text-xs sm:col-span-2">{tr("Actual product photos (up to 5 MB each)")}<input id="mart-seller-photos" type="file" accept="image/jpeg,image/png,image/webp" multiple className={input} /></label>
          </div>
          <button className={`${button} mt-3`} disabled={busy || !selectedCategory || !productForm.name || !productForm.price} onClick={() => void createProduct()}>{tr("Save product draft")}</button>
        </section>
      </>}
    </>}
  </div>;
}

function Field({ label, value, set, type = "text" }: { label: string; value: string; set: (v: string) => void; type?: string }) {
  return <label className="text-xs">{tr(label)}<input className={input} type={type} min={type === "number" ? "0" : undefined} step={type === "number" ? "0.01" : undefined} value={value} onChange={e => set(e.target.value)} /></label>;
}

function LicenceForm({ busy, run, documents }: { busy: boolean; run: (task: () => Promise<unknown>, success: string) => Promise<void>; documents: SellerData["documents"] }) {
  const [type, setType] = useState("fertilizer_licence"); const [number, setNumber] = useState(""); const [expiry, setExpiry] = useState(""); const [documentId, setDocumentId] = useState("");
  return <div className="mt-3 grid gap-2 sm:grid-cols-4"><label className="text-xs">{tr("Licence type")}<select className={input} value={type} onChange={e => setType(e.target.value)}>{[["fertilizer_licence","Fertiliser dealer"],["seed_licence","Seed"],["pesticide_licence","Pesticide"],["fssai_licence","FSSAI"],["other_licence","Other"]].map(([v,l]) => <option key={v} value={v}>{tr(l)}</option>)}</select></label>
    <label className="text-xs">{tr("Licence number")}<input className={input} value={number} onChange={e => setNumber(e.target.value)} /></label>
    <label className="text-xs">{tr("Valid until")}<input className={input} type="date" value={expiry} onChange={e => setExpiry(e.target.value)} /></label>
    <label className="text-xs">{tr("Uploaded licence document")}<select className={input} value={documentId} onChange={e => setDocumentId(e.target.value)}><option value="">{tr("Choose document")}</option>{documents.filter(d => d.doc_type === type).map(d => <option key={d.id} value={d.id}>{d.status} · {d.id.slice(0, 8)}</option>)}</select></label>
    <button className={`${secondary} self-end`} disabled={busy || number.length < 4 || !documentId} onClick={() => void run(() => sellerRequest("/me/licences", { method: "POST", body: JSON.stringify({ licence_type: type, licence_number: number, valid_until: expiry || null, document_id: documentId }) }), "Licence details saved and linked to its private document.")}>{tr("Save licence")}</button></div>;
}

function SellerProduct({ product, busy, run, refresh }: { product: Product; busy: boolean; run: (task: () => Promise<unknown>, success: string) => Promise<void>; refresh: () => Promise<void> }) {
  const [stock, setStock] = useState(String(product.stock_qty)); const [price, setPrice] = useState(String(product.price_paise / 100));
  const canEdit = ["draft", "needs_changes", "approved"].includes(product.status);
  const upload = async (file?: File) => { if (!file) throw new Error(tr("Choose a photo first.")); await uploadSellerFile(`/seller/products/${product.id}/photos`, "file", file); };
  return <article className="rounded-xl border border-line p-3"><div className="flex flex-wrap items-center justify-between gap-2"><div><b>{product.name}</b><p className="text-xs text-ink-soft">{product.brand || ""} · {product.id}</p></div><Status value={product.status} /></div>
    {product.review_reason && <p className="my-2 rounded bg-amber-50 p-2 text-xs">{tr("Admin feedback:")}{" "}{product.review_reason}</p>}
    {product.photos.length > 0 && <div className="my-2 flex flex-wrap gap-2">{product.photos.map(ph => <span key={ph.id} className="flex items-center gap-2 rounded bg-cream px-2 py-1 text-xs">{tr("Photo")}{" "}{ph.status}{ph.is_primary ? " · primary" : ""}{ph.reject_reason ? ` · ${ph.reject_reason}` : ""}
      {!ph.is_primary && <button className="underline" disabled={busy} onClick={() => void run(() => sellerRequest(`/products/${product.id}/photos/${ph.id}/primary`, { method: "POST" }), "Primary photo updated.")}>{tr("Set primary")}</button>}
      <button className="underline" disabled={busy} onClick={() => void run(() => sellerRequest(`/products/${product.id}/photos/${ph.id}`, { method: "DELETE" }), "Photo removed.")}>{tr("Remove")}</button>
    </span>)}</div>}
    <div className="mt-2 flex flex-wrap items-end gap-2"><label className="text-xs">{tr("Stock")}<input className="mt-1 w-24 rounded border border-line p-2" type="number" min="0" value={stock} onChange={e => setStock(e.target.value)} /></label>
      <button className={secondary} disabled={busy} onClick={() => void run(() => sellerRequest(`/products/${product.id}/stock`, { method: "POST", body: JSON.stringify({ stock_qty: Number(stock) }) }), "Stock updated.")}>{tr("Update stock")}</button>
      <label className="text-xs">{tr("Price ₹")}<input className="mt-1 w-28 rounded border border-line p-2" type="number" min="0.01" step="0.01" value={price} onChange={e => setPrice(e.target.value)} /></label>
      <button className={secondary} disabled={busy} onClick={() => void run(() => sellerRequest(`/products/${product.id}/price`, { method: "POST", body: JSON.stringify({ price_paise: Math.round(Number(price) * 100) }) }), "Price updated.")}>{tr("Update price")}</button>
      {canEdit && <label className="text-xs">{tr("Add photos")}<input className="block max-w-48 text-xs" type="file" accept="image/jpeg,image/png,image/webp" onChange={e => { const file = e.target.files?.[0]; if (file) void run(() => upload(file), "Photo uploaded for review."); }} /></label>}
      {product.status === "draft" || product.status === "needs_changes" ? <button className={button} disabled={busy} onClick={() => void run(() => sellerRequest(`/products/${product.id}/submit`, { method: "POST" }), "Product submitted for admin review.")}>{tr("Submit for review")}</button> : null}
      {!['archived','suspended','rejected'].includes(product.status) && <button className={secondary} disabled={busy} onClick={() => void run(() => sellerRequest(`/products/${product.id}/archive`, { method: "POST" }), "Product archived.")}>{tr("Archive")}</button>}
    </div>
  </article>;
}
