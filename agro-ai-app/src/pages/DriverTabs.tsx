import { ReactNode, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Icon, IconName } from "../components/Icon";
import { apiUrl } from "../lib/api";
import { driverApplication, lg, rupees } from "../lib/logisticsApi";
import { LgKey, useLg } from "../lib/logisticsText";

/** Loads once when a tab opens. */
function useLoad<T>(fetcher: () => Promise<T>) {
  const { t } = useLg();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetcher().then(setData).catch((e) => setError(e?.message || t("loadFail")));
  }, []);
  return { data, error };
}

const Loading = ({ error }: { error: string }) =>
  error ? <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>
    : <div className="h-40 animate-pulse rounded-3xl bg-white" />;

const Empty = ({ icon, title, text }: { icon: IconName; title: string; text: string }) => (
  <div className="card py-10 text-center">
    <Icon name={icon} size={34} className="mx-auto text-forest" />
    <p className="mt-2.5 text-sm font-semibold">{title}</p>
    <p className="mt-1 text-xs text-ink-soft">{text}</p>
  </div>
);

const Chip = ({ tone, children }: { tone: "ok" | "wait" | "off"; children: ReactNode }) => (
  <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${
    tone === "ok" ? "bg-leaf-pale text-forest" : tone === "wait" ? "bg-saffron-pale text-ink" : "border border-line text-ink-soft"}`}>{children}</span>
);

const Line = ({ label, value }: { label: ReactNode; value: ReactNode }) => (
  <div className="flex justify-between gap-3 text-sm"><span className="text-ink-soft">{label}</span><b className="text-right">{value}</b></div>
);

type TripRow = {
  id: string; ref: string; stage: string; village: string; drop: string; goods: string; weight_kg: number;
  fare_received_paise: number | null; fare_method: string | null; created_at: string;
};
const DONE = ["fare_received", "completed"];

export function DriverTrips() {
  const { t, when } = useLg();
  const { data, error } = useLoad(() => lg.get<{ trips: TripRow[] }>("/driver/trips"));
  const [filter, setFilter] = useState<"all" | "completed" | "cancelledTab">("all");
  if (!data) return <Loading error={error} />;
  const rows = data.trips.filter((r) =>
    filter === "all" || (filter === "completed" ? DONE.includes(r.stage) : r.stage === "cancelled"));
  const status = (stage: string): [LgKey, "ok" | "wait" | "off"] =>
    stage === "completed" ? ["completed", "ok"] : stage === "cancelled" ? ["cancelledTab", "off"]
      : stage === "disputed" ? ["s_disputed", "wait"] : stage === "fare_received" ? ["tripWaitFarmer", "wait"]
        : stage === "delivered" ? ["tripRecordFare", "wait"] : ["tripRunning", "wait"];

  return (
    <>
      <h1 className="page-title">{t("tabTrips")}</h1>
      {!data.trips.length ? <Empty icon="pin" title={t("noTripsDriver")} text={t("noTripsDriverSub")} /> : (
        <>
          <div className="flex flex-wrap gap-2">
            {(["all", "completed", "cancelledTab"] as const).map((f) => (
              <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}
                className={`pill ${filter === f ? "!border-forest !bg-forest !text-white" : ""}`}>{t(f)}</button>
            ))}
          </div>
          {!rows.length && <p className="text-sm text-ink-soft">{t("noneInFilter")}</p>}
          {rows.map((r) => {
            const [label, tone] = status(r.stage);
            return (
              <div key={r.id} className="card">
                <div className="flex justify-between gap-3">
                  <b className="text-sm">{r.village} → {r.drop}</b>
                  <b className="font-display text-lg">{rupees(r.fare_received_paise)}</b>
                </div>
                <p className="mb-2 mt-1 text-xs text-ink-soft">
                  {[when(r.created_at), r.ref, `${r.goods}, ${r.weight_kg} ${t("kg")}`, r.fare_method?.toUpperCase()].filter(Boolean).join(" · ")}
                </p>
                <Chip tone={tone}>{t(label)}</Chip>
              </div>
            );
          })}
          <p className="text-center text-xs text-ink-soft">{t("last50")}</p>
        </>
      )}
    </>
  );
}

type Entry = { kind: string; amount_paise: number; reference: string | null; note: string | null; at: string };

export function DriverBalance() {
  const { t, tx, when } = useLg();
  const { data, error } = useLoad(() => lg.get<{ balance_owed_paise: number; entries: Entry[] }>("/driver/ledger"));
  if (!data) return <Loading error={error} />;
  const owed = data.balance_owed_paise;

  return (
    <>
      <h1 className="page-title">{t("tabBalance")}</h1>
      <div className="rounded-[18px] bg-forest p-4 text-cream">
        <p className="text-sm">{t(owed < 0 ? "agroOwes" : "youOwe")}</p>
        <p className="font-display text-4xl font-bold">{rupees(Math.abs(owed))}</p>
        {owed >= 0 && <p className="text-xs">{t(owed > 0 ? "oweWhy" : "nothingOwed")}</p>}
      </div>
      {owed > 0 && (
        <div className="card">
          <p className="text-sm font-semibold">{t("howSettle")}</p>
          <p className="mt-1 text-xs text-ink-soft">{t("howSettleSub")}</p>
        </div>
      )}
      {!data.entries.length ? <Empty icon="card" title={t("noEntries")} text={t("noEntriesSub")} /> : (
        <>
          <h2 className="section-title">{t("history")}</h2>
          <div className="card flex flex-col gap-3">
            {data.entries.map((e, i) => (
              <Line key={i}
                label={<>{tx(`l_${e.kind}`)}<br /><span className="text-xs">{[when(e.at), e.reference || e.note].filter(Boolean).join(" · ")}</span></>}
                value={`${e.amount_paise < 0 ? "−" : "+"} ${rupees(Math.abs(e.amount_paise))}`} />
            ))}
          </div>
        </>
      )}
    </>
  );
}

type Doc = { id: string; doc_type: string; vehicle_id: string | null; status: string; expiry_date: string | null };
type Application = {
  profile: { full_name: string | null; phone: string | null; district: string | null; status: string };
  vehicles: { id: string; vehicle_type: string; registration_number: string; capacity_kg: number | null; status: string }[];
  documents: Doc[];
};

const SOON_DAYS = 30;
const RANK: Record<string, number> = { rejected: 2, approved: 0 };

export function DriverProfileTab({ me }: { me: { rating: number | null; completed_trips: number; rating_count?: number } }) {
  const navigate = useNavigate();
  const { t, tx, day } = useLg();
  const { data, error } = useLoad(() => driverApplication<Application>());
  if (!data) return <Loading error={error} />;
  const p = data.profile;

  // One row per document, however many sides were photographed; show the one needing attention.
  const docs = new Map<string, Doc>();
  for (const d of data.documents) {
    const key = `${d.doc_type}:${d.vehicle_id || ""}`;
    const seen = docs.get(key);
    if (!seen || (RANK[d.status] ?? 1) > (RANK[seen.status] ?? 1)) docs.set(key, d);
  }
  const state = (status: string, expiry?: string | null): [string, "ok" | "wait" | "off"] => {
    const left = expiry ? (new Date(`${expiry.slice(0, 10)}T23:59:59`).getTime() - Date.now()) / 86400000 : null;
    if (left !== null && left < 0) return [t("expired"), "wait"];
    if (status === "approved" && left !== null && left <= SOON_DAYS) return [t("expiresSoon"), "wait"];
    return [tx(`k_${status}`), status === "approved" ? "ok" : "wait"];
  };
  const item = (key: string, name: string, sub: string, status: string, expiry?: string | null) => {
    const [label, tone] = state(status, expiry);
    return (
      <div key={key} className="flex justify-between gap-3 border-t border-line py-2.5">
        <span><span className="block text-sm font-semibold">{name}</span><span className="text-xs text-ink-soft">{sub}</span></span>
        <span><Chip tone={tone}>{label}</Chip></span>
      </div>
    );
  };

  return (
    <>
      <h1 className="page-title">{t("tabProfile")}</h1>
      <div className="card">
        <div className="flex items-center gap-3">
          <span className="flex h-12 w-12 items-center justify-center rounded-full bg-leaf-pale font-display text-xl font-bold text-forest">{(p.full_name || "?").slice(0, 1)}</span>
          <span>
            <span className="block text-base font-semibold">{p.full_name}</span>
            {p.status === "approved" && <span className="text-xs font-semibold text-forest">{t("verified")}</span>}
          </span>
        </div>
        <div className="mt-3 flex flex-col gap-2">
          {p.phone && <Line label={t("phone")} value={`••••• •${p.phone.slice(-4)}`} />}
          {p.district && <Line label={t("district")} value={p.district} />}
          <Line label={t("ratingLabel")} value={me.rating !== null ? `★ ${me.rating}` : t("noRating")} />
          <Line label={t("tripsCompleted")} value={me.completed_trips} />
        </div>
      </div>
      <div className="card">
        <p className="section-title mb-2">{t("vehicle")}</p>
        {data.vehicles.map((v) => item(v.id, `${v.vehicle_type.replace(/_/g, " ")} · ${v.registration_number}`,
          v.capacity_kg ? t("capacity", { n: v.capacity_kg }) : "", v.status))}
      </div>
      <div className="card">
        <p className="section-title mb-2">{t("documents")}</p>
        {!docs.size && <p className="text-sm text-ink-soft">{t("noDocuments")}</p>}
        {[...docs.entries()].map(([key, d]) => item(key, tx(`doc_${d.doc_type}`),
          d.expiry_date ? t("validUntil", { d: day(d.expiry_date) }) : t("noExpiry"), d.status, d.expiry_date))}
      </div>
      <button className="btn-outline" onClick={() => window.open(apiUrl("/logistics/application"), "_blank")}>{t("updateWeb")}</button>
      <button className="btn-outline" onClick={() => navigate("/about")}>{t("help")}</button>
      <button className="btn-outline" onClick={() => navigate("/transport")}>{t("leaveDriver")}</button>
    </>
  );
}
