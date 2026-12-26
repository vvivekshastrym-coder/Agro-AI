import { PageHeader } from "../components/PageHeader";
import { Icon, IconName } from "../components/Icon";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApp } from "../lib/AppContext";
import { LgConfig, lg, rupees } from "../lib/logisticsApi";
import { LgKey, useLg } from "../lib/logisticsText";

type Row = {
  id: string; ref: string; stage: string; drop: string; village: string; vehicle_type: string;
  amount_paise: number | null; updated_at: string; created_at: string;
};

const WHY: [IconName, LgKey, LgKey][] = [
  ["card", "why1", "why1s"], ["shield", "why2", "why2s"], ["lock", "why3", "why3s"], ["bank", "why4", "why4s"],
];

/** Logistics home. Opens the Coming-soon screen until the owner switches booking on. */
export default function Transport() {
  const navigate = useNavigate();
  const { profile } = useApp();
  const { t, tx, when } = useLg();
  const [cfg, setCfg] = useState<LgConfig | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [isDriver, setIsDriver] = useState(false);
  const [failed, setFailed] = useState("");
  const [village, setVillage] = useState("");
  const [drop, setDrop] = useState("");

  useEffect(() => { setVillage((v) => v || profile?.village || ""); }, [profile]);

  useEffect(() => {
    (async () => {
      try {
        const c = await lg.get<LgConfig>("/config");
        if (!c.booking_enabled) {
          navigate("/coming-soon/logistics", { replace: true });
          return;
        }
        setCfg(c);
        setRows((await lg.get<{ bookings: Row[] }>("/bookings")).bookings);
      } catch (e: any) {
        setFailed(e?.message || t("loadFail"));
      }
      lg.get("/driver/me").then(() => setIsDriver(true)).catch(() => setIsDriver(false));
    })();
  }, [navigate]);

  const book = (vehicle = "") => navigate("/transport/book", { state: { village, drop, vehicle } });
  const open = rows.filter((r) => !["completed", "cancelled"].includes(r.stage));
  const past = rows.filter((r) => ["completed", "cancelled"].includes(r.stage));
  const label = (key: string) => cfg?.vehicle_types.find((v) => v.key === key)?.label || key;

  return (
    <div className="mx-auto flex max-w-[560px] flex-col gap-4 p-4 lg:py-8">
      <div className="flex items-center justify-between gap-2">
        <PageHeader title={t("transport")} />
        {isDriver && (
          <button onClick={() => navigate("/driver")} className="pill !border-forest !text-forest">{t("driverMode")}</button>
        )}
      </div>
      {failed && <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{failed}</p>}
      {!cfg && !failed && <div className="h-40 animate-pulse rounded-3xl bg-white" />}
      {cfg && (
        <>
          <div className="rounded-[18px] bg-forest p-4 text-cream">
            <p className="font-display text-[22px] font-bold leading-tight">{t("whereLoad")}</p>
            <p className="mt-1.5 text-xs opacity-90">{t("seeFirst")}</p>
            <div className="mt-3 rounded-2xl bg-white px-3.5 text-ink">
              {([["pickup", village, setVillage, "village"], ["drop", drop, setDrop, "whereTo"]] as const).map(([name, value, set, hint]) => (
                <label key={name} className="flex items-center gap-3 border-b border-line py-2 last:border-0">
                  <Icon name="pin" className={name === "pickup" ? "text-saffron" : "text-forest"} />
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs text-ink-soft">{t(name)}</span>
                    <input className="min-h-8 w-full bg-transparent text-sm font-semibold outline-none placeholder:font-normal"
                      value={value} placeholder={t(hint)} onChange={(e) => set(e.target.value)} />
                  </span>
                </label>
              ))}
            </div>
            <button onClick={() => book()} className="mt-3 flex min-h-[52px] w-full items-center justify-center gap-2 rounded-[14px] bg-saffron font-semibold text-ink">
              <Icon name="truck" /> {t("seeVehicles")}
            </button>
          </div>

          {cfg.booking_phone && (
            <a href={`tel:${cfg.booking_phone.replace(/ /g, "")}`} className="btn-outline flex min-h-[52px] items-center justify-center">
              {t("callToBook")}: {cfg.booking_phone}{cfg.booking_phone_hours ? ` (${cfg.booking_phone_hours})` : ""}
            </a>
          )}

          <div className="no-scrollbar -mx-4 flex gap-2 overflow-x-auto px-4">
            {cfg.vehicle_types.map((v) => (
              <button key={v.key} onClick={() => book(v.key)} className="pill whitespace-nowrap">
                <Icon name="truck" size={18} className="text-forest" /> {v.label}
              </button>
            ))}
          </div>

          {open.map((r) => (
            <button key={r.id} onClick={() => navigate(`/transport/${r.id}`)} className="card !border-forest text-left">
              <span className="flex justify-between gap-2 text-sm">
                <b>{t("activeTrip")}</b><span className="rounded-full bg-saffron-pale px-2 text-xs font-bold">{r.ref}</span>
              </span>
              <span className="mt-1 block text-sm">{r.village} → {r.drop}</span>
              <span className="mt-1 block text-sm font-semibold text-forest">{tx(`s_${r.stage}`)}</span>
              <span className="block text-xs text-ink-soft">{t("lastUpdate")}: {when(r.updated_at)}</span>
            </button>
          ))}

          <h2 className="section-title">{t("whyBook")}</h2>
          <div className="grid grid-cols-2 gap-2.5">
            {WHY.map(([icon, title, sub]) => (
              <div key={title} className="card !p-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-leaf-pale text-forest"><Icon name={icon} /></span>
                <p className="mt-2 text-sm font-semibold">{t(title)}</p>
                <p className="text-xs text-ink-soft">{t(sub)}</p>
              </div>
            ))}
          </div>

          <h2 className="section-title">{t("bookAgain")}</h2>
          {!rows.length && <p className="text-sm text-ink-soft">{t("noTrips")}</p>}
          {past.map((r) => (
            <button key={r.id} onClick={() => navigate(`/transport/${r.id}`)} className="card flex items-center gap-3 text-left">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-saffron-pale text-forest"><Icon name="truck" /></span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold">{r.village} → {r.drop}</span>
                <span className="text-xs text-ink-soft">
                  {when(r.created_at)} · {label(r.vehicle_type)}{r.amount_paise ? ` · ${rupees(r.amount_paise)}` : ""}
                </span>
                <span className="mt-1 block w-fit rounded-full bg-leaf-pale px-2 py-0.5 text-xs font-semibold text-forest">{tx(`s_${r.stage}`)}</span>
              </span>
            </button>
          ))}

          <button onClick={() => navigate("/about")} className="btn-outline">{t("help")}</button>
        </>
      )}
    </div>
  );
}
